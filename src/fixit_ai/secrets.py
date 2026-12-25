import re
import sys

_BASELINE_VALUE = (
    r'(?s:"(?P<double>(?:\\.|[^"\\\r\n])*)"|'
    r"'(?P<single>(?:\\.|[^'\\\r\n])*)'|"
    r'(?P<bare>(?:\$\([^()"\'\r\n]*\)|[^\s;&|"\'`])+))'
)

_BASELINE_PATTERNS = (
    re.compile(
        r'(?i)(?P<prefix>\b(?!TOKEN_COUNT\b)(?:'
        r'(?:API_?KEY|ACCESS_?KEY(?:_ID)?|SECRET(?:_KEY)?|TOKEN|'
        r'PASS(?:WORD|WD)?|CREDENTIALS?)|'
        r'[A-Z_][A-Z0-9_]*(?:_KEY|_TOKEN|_SECRET|_PASS(?:WORD|WD)?|_CREDENTIALS?)'
        r')(?:_[A-Z0-9]+)*\b\s*=\s*)' + _BASELINE_VALUE
    ),
    re.compile(
        r'(?i)(?P<prefix>--(?:api[-_]?key|apikey|access[-_]?key|client[-_]?secret|'
        r'password|passwd|token|secret)(?:\s*=\s*|\s+))' + _BASELINE_VALUE
    ),
    re.compile(
        r'(?i)(?P<prefix>\b(?:'
        r'(?:proxy-)?authorization\s*:\s*(?:(?:bearer|basic|token)\s+|'
        r'(?!(?:bearer|basic|token)(?:\s|["\']|$)))|'
        r'(?:x-)?api[-_]?key\s*:\s*|'
        r'(?:x-)?(?:auth|access)[-_]?token\s*:\s*'
        r'))' + _BASELINE_VALUE
    ),
    re.compile(
        r'(?i)(?<![A-Z0-9_])(?P<prefix>["\']?(?:'
        r'api[-_ ]?key|apikey|access[-_ ]?key|client[-_ ]?secret|password|passwd|'
        r'auth[-_ ]?token|token|secret|credentials?'
        r')["\']?\s*(?:=\s*|:\s+|:(?=["\'])))' + _BASELINE_VALUE
    ),
)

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
    r'(?i)' + _NAME + r'--(?!(?:no|ask)[-_])(?:[a-z0-9]+[-_])*(?:'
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
    r'(?i)\b' + _NAME + r'(?:set-)?cookie(?:\\?["\'])?\s*:(?:\\?\s)*(?=(?:"[^"\r\n=\ufde8]*"|\'[^\'\r\n=\ufde8]*\'|[^\s=;,"\'\ufde8])*(?:"[^"\r\n=\ufde8]*|\'[^\'\r\n=\ufde8]*)?\ufde8|(?:\\?["\'])?[^\s=;,"\']+=))'
)
_COOKIE_MORE = re.compile(r'(?:;[ \t]*|[&|]+)(?=[^\s;&|"\'])')

_LABEL = re.compile(
    r'(?i)(?<![A-Z0-9_])(?:\\?["\'])?' + _NAME +
    r'api[-_ ]?key|access[-_ ]?key|client[-_ ]?secret|password|passwd|passphrase|'
    r'auth[-_ ]?token|token|secret|credentials?'
    r')(?:\\?["\'])?\s*(?:=\s*|:\s+|:(?=(?:\\|\$)?["\']))'
)

_WORD_END = r'(?=(?:\[REDACTED\])*(?:[\s;&|)`]|$))'

_COMMAND_OPTION = re.compile(
    r'(?i)\b' + _NAME + r'(?:'
    r'curl\b(?:[^\r\n;&|]|\\\n){0,500}?\s(?:-[a-z0-9#]*u|--user(?!-agent)|--proxy-user)(?:\s*=\s*|\s*)'
    r'(?:(?=(?:"[^"\r\n:\ufdd3]*"|\'[^\'\r\n:\ufdd3]*\'|\\.|[^\s:"\'\\\ufdd3])*(?:"[^"\r\n:\ufdd3]*|\'[^\'\r\n:\ufdd3]*)?\ufdd3)|'
    r'(?:"[^"\r\n:]*"|\'[^\'\r\n:]*\'|\\[^:]|[^\s:"\'\\])*'
    r'(?:(?:"[^"\r\n:]*|\'[^\'\r\n:]*)\\?:(?!//|\[REDACTED\]["\']' + _WORD_END + r')|'
    r'\\?:(?!//|["\']\[REDACTED\]["\']' + _WORD_END + r'|\[REDACTED\](?:["\'\s]|$))))|'
    r'sshpass(?:\s|\\\n)+(?:-v(?:\s|\\\n)+)?-p\s*|'
    r'(?<!-name )(?<!-name=)(?:mysql|mysqldump|mysqladmin|mariadb)\b(?:[^\r\n;&|]|\\\n){0,500}?\s(?-i:-p)(?=\S)'
    r'(?!(?:[\d.]+:)?\d{1,5}:\d{1,5}(?:/\w+)?(?:\s|$))'
    r'(?:(?=(?-i:rint(?:0|f|x)?|rune|ath|erm|v)(?P<option>\'\\\'\'{0,2}|\\"|["\']?)(?:[\s;&|)`]|$)))?'
    r'))'
)

_FILE_COMMAND = re.compile(
    r'(?:^|[\s"\'/(`])(?:g?find|mkdir)\s(?:\\[()]|[^;&|()`\n])*\Z'
)
_RUNS_COMMAND = re.compile(r'\s-(?:exec|ok)(?:dir)?\s')

_VALUE_PATTERNS = (
    (_ASSIGNMENT, False),
    (_FLAG, False),
    (_HEADER, True),
    (_COOKIE, True),
    (_LABEL, False),
    (_COMMAND_OPTION, True),
)

_URL_USER = r'(?P<prefix>\b[a-z][a-z0-9+.-]{0,30}://[^/@\s:"\']*:)'

_CREDENTIAL_URL = re.compile(r'(?i)' + _URL_USER + r'[^/\s"\']+(?=@)')

_PORT_VARIABLE = r'\$(?:(?:\w*_)?PORT|\{(?:(?:\w*_)?PORT(?::?-\d*)?|\w+:?-\d{1,5})\})'

_SLASHED_CREDENTIAL_URL = re.compile(
    r'(?i)(?!https?://(?:(?:localhost|[\d.]+):' + _PORT_VARIABLE + r'[/?#]|'
    r'[^/@\s:"\']*:' + _PORT_VARIABLE + r'/(?:[^@\s"\']*/)?@))' +
    _URL_USER + r'(?!\d{1,5}[/?#]|\$\{?\w+(?::-\d+)?\}?/@)[^@\s"\']+(?=@)'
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

_ESCAPED_STRING = re.compile(
    r"""(?s)\\(["'])(?:\\\\(?:\\.|[^\\])|(?!\\\1)\\[^\\]|[^\\])*?\\\1"""
)
_CONTRACTION = re.compile(r"(?i:(?<=[a-z])'(?=(?:t|s|re|ve|ll|d|m)\b))")
_QUOTED_WORD = re.compile(
    r'(?s)"(?P<double>(?:\\.|[^"\\])*)"|' + _CONTRACTION.pattern +
    r"|\$'(?P<ansi>(?:\\.|[^'\\])*)'?|(?P<word>(?:'[^']*'|\\')+(?:'[^']*\Z)?)|\\."
)
_JOINED_PIECE = re.compile(
    r'(?s)"(?P<double>(?:\\.|[^"\\])*)"|\$\'(?P<ansi>(?:\\.|[^\'\\])*)\'|\'(?P<single>[^\']*)\'|\\(?P<escaped>.)|'
    r'\$\([^()"\'\r\n]*\)|`[^`"\'\r\n]*`|\$\{[^{}"\'\s]*\}|[^\s;&|<>()"\'\\`]'
)
_ANY_REDACTED = re.compile(r"(?<![\"'])(?:[\"']*\[REDACTED\][\"']*)+")
_ALIAS_START = (
    r"(?s)(?:alias (?:-- )?)?(?:'[^']*'|\\.|[^\s'\"\\=])+="
    r"(?:\$'(?:\\.|[^'\\])*'|'[^']*'|\"(?:\\.|[^\"\\])*\"|\\.|\$(?!')|[^\s'\"\\$])"
)
_ALIAS = re.compile(_ALIAS_START + r"+(?<!=)(?:\n|\Z)")
_CUT_ALIAS = re.compile(_ALIAS_START + r"*(?:\$'(?:\\.|[^'\\])*|'[^']*|\"(?:\\.|[^\"\\])*)\Z")
_KEPT_ESCAPE = "\ufdd2"
_HAS_COLON = "\ufdd3"
_HAS_EQUALS = "\ufde8"
_SET_ASIDE = re.compile("\ufdd0([0-9]+)\ufdd3?\ufde8?\ufdd1")
_ANSI_REST = re.compile(r"(?s)'(?:\\.|[^'\\])*'")
_BACKTICK = re.compile(r"(?s)\\.|(`)")
_BACKTICKS = re.compile(r"(?s)`(?:\\.|[^`\\])*`")
_MAX_DEPTH = 20
_ESCAPED_MARKS = "".join(chr(0xfdd4 + depth) for depth in range(_MAX_DEPTH))
_RESERVED = re.compile("[\ufdd0-\ufdef]")
_ADJOINING = re.compile(r"""["'][\ufdd4-\ufdef]*[^\s;&|<>(),}\]:\\\ufdd4-\ufdef]""")
_ANSI_ESCAPES = {"'": "'", "\\": "\\", "n": "\n", "t": "\t"}
_OPENS_WORD = re.compile(r"""(?:^|\W|["'][^\s"']*|\$\w+|(?:^|\s)-\w)\Z""")
_WORD_BOUNDARY = re.compile(r"[\s;&|)]|\[REDACTED\]|\Z")
_REDACTED = "[REDACTED]"


class _SetAside(list):
    """Contents taken out of the text, and whether joined words still have to be checked."""
    check_joined = True


def _enclosing_quotes(text: str) -> list:
    """Return, per index, the opening-quote index that encloses it, or -1."""
    contractions = {match.start() for match in _CONTRACTION.finditer(text)}
    enclosing = []
    opened = -1
    index = 0
    while index < len(text):
        char = text[index]
        enclosing.append(opened)
        if (char == "\\" and index + 1 < len(text)
                and (opened < 0 or text[opened] == '"' or text[opened - 1:opened] == "$")):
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


def _in_backticks(text: str, start: int, enclosing: list) -> bool:
    """Return whether a backtick is open at start, leaving out those in a single-quoted string that has ended."""
    opened = False
    for match in _BACKTICK.finditer(text, 0, start):
        quote = enclosing[match.start()]
        if match[1] and (quote < 0 or text[quote] == '"' or quote == enclosing[start]):
            opened = not opened
    return opened


def _value_end(text: str, start: int, outer: str, enclosing: list, ends: dict) -> int:
    """Return the end of the shell word or quoted string that begins at start."""
    index = start
    in_backticks = _in_backticks(text, start, enclosing)
    while index < len(text):
        char = text[index]
        if char.isspace() or char in ";&|" or char == "`" and in_backticks:
            break
        if index > start and char in ",)}]" and text[index - 1] in "\"'":
            break
        if char == "`" or text.startswith("$(", index):
            if char == "`":
                rest = _BACKTICKS.match(text, index)
                closing = rest.end() - 1 if rest else -1
            else:
                closing = _substitution_end(text, index + 2, ends)
            if closing >= 0 and not (outer and outer in text[index:closing]):
                index = closing + 1
                continue
        if char == "\\" and index + 1 < len(text):
            if text[index + 1] in "\"'":
                if index > start:
                    if outer:
                        break
                else:
                    closing = _ESCAPED_STRING.match(text, index)
                    if closing is None:
                        closing = re.compile(r"(?s)\\([\"']).*?\\\1").match(text, index)
                    if closing:
                        return closing.end()
            index += 2
            continue
        if char in "\"'":
            if index > start and char == outer:
                break
            closing = _closing_quote(text, index + 1, char)
            if outer and char != outer:
                enclosing_end = _closing_quote(text, index + 1, outer)
                if 0 <= enclosing_end and not 0 <= closing < enclosing_end:
                    if index == start:
                        return enclosing_end
                    index += 1
                    continue
            if closing < 0:
                return index if char == outer else len(text)
            index = closing + 1
            continue
        index += 1
    return min(index, len(text))


def _opens_word(text: str, quote: int) -> bool:
    return _OPENS_WORD.search(text[max(0, quote - 64):quote]) is not None


def _redact_baseline(match, enclosing: list) -> str:
    prefix = match.group("prefix")
    start = match.end("prefix")
    opened = enclosing[start]
    if match.group("bare") is None and opened >= 0 and _opens_word(match.string, opened):
        outer = match.string[opened]
        if match.string.find(outer, start, match.end()) >= 0:
            return match.group()
    if match.group("double") is not None:
        return f'{prefix}"{_REDACTED}"'
    if match.group("single") is not None:
        return f"{prefix}'{_REDACTED}'"
    return prefix + _REDACTED + ("\\" if match.group("bare").endswith("\\") else "")


def _innermost_quote(text: str, opened: int, end: int) -> tuple:
    """Return the position and character of the quote around end, and of its parent."""
    if opened < 0:
        return opened, "", ""
    outer = text[opened]
    other = "'" if outer == '"' else '"'
    if text.count(other, opened + 1, end) % 2:
        outer_end = _closing_quote(text, end, outer)
        if outer_end >= 0 and text.find(other, end, outer_end) < 0:
            return opened, outer, ""
        return text.rfind(other, opened + 1, end), other, outer
    return opened, outer, ""


def _redacted_value(value: str) -> str:
    for quote in ('\\"', "\\'", '"', "'"):
        size = len(quote)
        if (len(value) >= 2 * size and value.startswith(quote) and value.endswith(quote)
                and quote not in value[size:-size]):
            return quote + _REDACTED + quote
    return _REDACTED


def _redact_values(text: str, pattern, whole_argument: bool, quoted: bool) -> str:
    match = pattern.search(text)
    if match is None:
        return text
    enclosing = _enclosing_quotes(text)
    ends = {}
    parts = []
    copied = 0
    while match is not None:
        start = end = match.end()
        opened, outer, parent = _innermost_quote(text, enclosing[start], match.end("name"))
        option = match.groupdict().get("option")
        file_command = None if option is None else _FILE_COMMAND.search(
            text, max(0, match.start("name") - 200), match.start("name"))
        if (file_command and (option in ("", outer) or "\\" in option)
                and not _RUNS_COMMAND.search(text, file_command.start(), start)):
            match = pattern.search(text, end)
            continue
        adjoining = _ADJOINING.match(text, start) and text[start + 1] != parent
        if not outer or text[start:start + 1] != outer:
            end = _value_end(text, start, outer, enclosing, ends)
            if outer and (whole_argument or opened == match.start("name") - 1):
                end = max(end, _closing_quote(text, start, outer))
            elif quoted and not outer and (whole_argument or (
                    match.start("name") == 0 and text[start:start + 1] not in ("'", '"'))):
                end = len(text)
            more = _COOKIE_MORE.match(text, end) if pattern is _COOKIE else None
            while more is not None:
                end = _value_end(text, more.end(), outer, enclosing, ends)
                more = _COOKIE_MORE.match(text, end)
        elif adjoining:
            certain = _opens_word(text, enclosing[start])
            if certain and not parent:
                start += 1
            end = _value_end(text, start, "", enclosing, ends)
            closing = _closing_quote(text, start, parent) if parent and certain else -1
            if 0 <= closing < end:
                end = closing
                if not _WORD_BOUNDARY.match(text, end + 1):
                    parts.extend((text[copied:start], _redacted_value(text[start:end]), parent))
                    start = copied = end + 1
                    end = _value_end(text, start, "", enclosing, ends)
        elif parent and text[start + 1:start + 2] == parent and not _WORD_BOUNDARY.match(text, start + 2):
            start += 2
            end = _value_end(text, start, "", enclosing, ends)
        if end > start:
            parts.extend((text[copied:start], _redacted_value(text[start:end])))
            copied = end
            if (outer and text[end:end + 1] == outer and text[end + 1:end + 2] != parent
                    and (_ADJOINING.match(text, end) or text.startswith("'\\''", end))):
                parts.extend((text[copied:end + 1], _REDACTED))
                end += 1
                while text.startswith("\\'", end):
                    end += 2
                end = copied = _value_end(text, end, parent, enclosing, ends)
        match = pattern.search(text, max(end, match.start() + 1))
    parts.append(text[copied:])
    return "".join(parts)


def _unescape(text: str, escapes: dict) -> str:
    def decode(escape):
        kept = escape[0] if escape[1] in "'\" \t\n" else _KEPT_ESCAPE + escape[0]
        return escapes.get(escape[1], kept)

    return re.sub(r"(?s)\\(.)", decode, text)


def _unescape_double(text: str, mark: str, quote: bool) -> str:
    """Remove one layer of double-quote escapes, putting mark before each `$` or backtick that had one."""
    def decode(match):
        slashes = len(match[1])
        char = match[2]
        kept = "\\" * (slashes // 2)
        if slashes % 2 == 0:
            return kept + char
        if char and char in "$`":
            return mark + kept + char
        if char == '"' and quote:
            return kept + char
        return kept + ("" if char and char in "'\" \t\n" else _KEPT_ESCAPE) + "\\" + char

    return re.sub(r"(?s)(\\+)(.?)", decode, text)


def _escape_double(text: str, mark: str, quote: bool) -> str:
    def encode(match):
        if match[1] is not None:
            return "\\\\" * len(match[1]) + "\\" + match[2]
        if len(match[0]) == 2:
            return "\\"
        return "\\" + match[0] if match[0] == "\\" or quote else match[0]

    return re.sub(mark + r"(\\*)([$`])|" + _KEPT_ESCAPE + r"\\|[\\\"]", encode, text)


def _escaped_quotes(text: str) -> list:
    return [match.end() - 1 for match in re.finditer(r'(\\*)"', text) if len(match[1]) % 2]


def _hides_misplaced_quotes(text: str, quoted: bool, set_aside: list, depth: int) -> bool:
    """Return whether text escapes double quotes outside all quotes and holds a secret without the escapes."""
    escaped = _escaped_quotes(text)
    if not escaped or depth >= _MAX_DEPTH:
        return False
    enclosing = _enclosing_quotes(text)
    if all(enclosing[index] >= 0 for index in escaped):
        return False
    unescaped = _unescape_double(text, "", True)
    return _redact(unescaped, quoted, set_aside, depth + 1) != unescaped


def _redact_backticks(text: str, in_double: bool, set_aside: list, depth: int) -> str:
    """Redact inside backticks, or hide them all when it is unclear what their quotes mean."""
    quotes = _escaped_quotes(text) if in_double else []
    escaped = len(quotes)
    enclosing = _enclosing_quotes(text) if quotes else []
    unclear = escaped % 2 == 1 or 0 < escaped < text.count('"') or (
        sum(enclosing[index] < 0 for index in quotes) % 2 == 1)
    mark = _ESCAPED_MARKS[depth]
    inner = _unescape_double(text, mark, escaped > 0)
    redacted = _redact(inner, False, set_aside, depth + 1)
    if redacted != inner:
        return _REDACTED if unclear else _escape_double(redacted, mark, escaped > 0)
    return _redact(text, False, set_aside, depth + 1) if unclear else text


def _substitution_end(text: str, start: int, ends: dict) -> int:
    """Return the index of the parenthesis that closes a $( whose contents begin at start, or -1.

    Record in ends the answer for every $( met on the way, so that none is scanned twice.
    """
    if start in ends:
        return ends[start]
    closers = [(")", start)]
    index = start
    while index < len(text):
        char = text[index]
        closer = closers[-1][0]
        if char == "\\":
            index += 2
            continue
        if char == closer:
            opened = closers.pop()[1]
            if opened >= 0:
                ends[opened] = index
            if not closers:
                return index
        elif char == '"':
            closers.append(('"', -1))
        elif char == "`":
            rest = _BACKTICKS.match(text, index)
            index = rest.end() - 1 if rest else index
        elif text.startswith("$(", index):
            closers.append((")", index + 2))
            index += 1
        elif closer == ")":
            if char == "(":
                closers.append((")", -1))
            elif char == "'":
                ansi = _ANSI_REST.match(text, index) if text[index - 1:index] == "$" else None
                index = ansi.end() - 1 if ansi else text.find("'", index + 1)
                if index < 0:
                    break
        index += 1
    ends.update((opened, -1) for _, opened in closers)
    return -1


def _set_aside(contents: str, original: str, set_aside: list) -> str:
    """Store contents and return a placeholder that tells later rules which separators the original held."""
    set_aside.append(contents)
    colon = _HAS_COLON if re.search(r":(?!//)|" + _HAS_COLON, original) else ""
    equals = _HAS_EQUALS if re.search("[=" + _HAS_EQUALS + "]", original) else ""
    return f"\ufdd0{len(set_aside) - 1}{colon}{equals}\ufdd1"


def _redact_substitutions(text: str, set_aside: list, depth: int) -> str:
    """Redact each $(...) or `...` that contains quotes as its own command, and set it aside."""
    if depth >= _MAX_DEPTH or not ("$(" in text or "`" in text):
        return text
    contractions = {match.start() for match in _CONTRACTION.finditer(text)}
    parts = []
    ends = {}
    copied = index = 0
    in_double = False
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == '"':
            in_double = not in_double
        elif char == "'" and not in_double and index not in contractions:
            ansi = _ANSI_REST.match(text, index) if text[index - 1:index] == "$" else None
            closing = ansi.end() - 1 if ansi else text.find("'", index + 1)
            index = max(index, closing)
        elif char == "`" or text.startswith("$(", index):
            start = index + (1 if char == "`" else 2)
            if char == "`":
                rest = _BACKTICKS.match(text, index)
                end = after = rest.end() - 1 if rest else -1
                while end > start and text[end - 1] in _ESCAPED_MARKS:
                    end -= 1
            else:
                end = after = _substitution_end(text, start, ends)
            if end >= 0 and ("'" in text[start:end] or '"' in text[start:end]):
                if char == "`":
                    contents = _redact_backticks(text[start:end], in_double, set_aside, depth)
                else:
                    contents = _redact(text[start:end], False, set_aside, depth + 1)
                parts.extend((text[copied:start], _set_aside(contents, text[start:end], set_aside)))
                copied = end
            index = max(index, after)
        index += 1
    parts.append(text[copied:])
    return "".join(parts)


def _redact_nested_quotes(match, set_aside: list, depth: int) -> str:
    """Redact inside a quoted word that contains quotes, and hide the word from later rules."""
    original = match.group()
    if depth >= _MAX_DEPTH:
        return original
    quote = "'"
    if match.group("double") is not None:
        opening = quote = '"'
        escapes = None
        inner = _unescape_double(match.group("double"), _ESCAPED_MARKS[depth], True)
    elif match.group("ansi") is not None:
        opening = "$'"
        escapes = {char: "\\" + name for name, char in _ANSI_ESCAPES.items()}
        inner = _unescape(match.group("ansi"), _ANSI_ESCAPES)
    elif match.group("word") is not None:
        opening = "'"
        pieces = re.findall(r"\\'|'[^']*'?", original)
        if "\\'" in pieces:
            escapes = {"'": "'\\''"}
            inner = "".join("'" if piece == "\\'" else piece.strip("'") for piece in pieces)
        else:
            escapes = {"'": "''"}
            inner = "'".join(piece.strip("'") for piece in pieces)
    else:
        return original
    other = inner.count("'" if quote == '"' else '"')
    if (other == 0 or other % 2) and not any(mark in inner for mark in (quote, "\\", "\n", "$(", "`")):
        return original
    if _ADJOINING.match(match.string, match.end() - 1):
        return original
    redacted = _redact(inner, True, set_aside, depth + 1)
    if redacted != inner:
        if escapes is None:
            encoded = _escape_double(redacted, _ESCAPED_MARKS[depth], True)
        else:
            encoded = re.sub(
                _KEPT_ESCAPE + r"\\|(?s:.)",
                lambda match: "\\" if len(match[0]) == 2 else escapes.get(match[0], match[0]),
                redacted,
            )
        original = opening + encoded + opening[-1]
    elif _REDACTED not in original:
        return original
    size = len(opening) if original.startswith(opening) and original.endswith(opening[-1]) else 0
    end = len(original) - (1 if size else 0)
    return original[:size] + _set_aside(original[size:end], inner + ":=", set_aside) + original[end:]


def _mark_literal(text: str, mark: str) -> str:
    return re.sub("[$`]", lambda char: mark + char[0], text)


def _redact_joined_word(match, set_aside: list, depth: int) -> tuple:
    """Redact a quoted word and the pieces that adjoin it as the one word a shell makes of them.

    Return the word in double quotes, or an empty string if nothing more was hidden, and the index after it.
    """
    text = match.string
    if not any(match.group("double", "ansi", "word")) or not _ADJOINING.match(text, match.end() - 1):
        return "", match.end()
    mark = _ESCAPED_MARKS[depth]
    decoded = []
    index = match.start()
    while piece := _JOINED_PIECE.match(text, index):
        index = piece.end()
        if piece["double"] is not None:
            decoded.append(_unescape_double(piece["double"], mark, True))
        elif piece["ansi"] is not None:
            decoded.append(_mark_literal(_unescape(piece["ansi"], _ANSI_ESCAPES), mark))
        elif piece["single"] is not None or piece["escaped"] is not None:
            decoded.append(_mark_literal(piece["single"] if piece["escaped"] is None else piece["escaped"], mark))
        else:
            decoded.append(piece[0])
    inner = "".join(decoded)
    unchecked = _SetAside(set_aside)
    unchecked.check_joined = False
    redacted = _redact(inner, True, unchecked, depth + 1)
    if _ANY_REDACTED.sub(_REDACTED, redacted) == _ANY_REDACTED.sub(_REDACTED, inner):
        return "", index
    return '"' + _escape_double(redacted, mark, True) + '"', index


def _redact_joined_words(text: str, set_aside: list, depth: int) -> str:
    parts = []
    copied = 0
    match = _QUOTED_WORD.search(text)
    while match is not None:
        word, end = _redact_joined_word(match, set_aside, depth)
        if word:
            parts.extend((text[copied:match.start()], word))
            copied = end
        match = _QUOTED_WORD.search(text, end)
    parts.append(text[copied:])
    return "".join(parts)


def _restore(text: str, set_aside: list, first: int) -> str:
    """Put back what was set aside at index first or later."""
    restored = None
    while restored != text:
        restored = text
        text = _SET_ASIDE.sub(
            lambda match: set_aside[int(match[1])] if int(match[1]) >= first else match[0], text)
    return text


def _redact(text: str, quoted: bool, set_aside: list, depth: int) -> str:
    first = len(set_aside)
    text = _redact_substitutions(text, set_aside, depth)
    words = len(set_aside)
    if depth > 0 and _hides_misplaced_quotes(text, quoted, set_aside, depth):
        return _REDACTED
    text = _QUOTED_WORD.sub(lambda match: _redact_nested_quotes(match, set_aside, depth), text)
    text = re.sub(
        r'(?i)(["\'])(\b(?:proxy-)?authorization\s*:\s*)(?:AWS4-HMAC-SHA256|Digest)\s+(?:\\.|(?!\1)[^\\\r\n])*\1',
        r'\1\2[REDACTED]\1', text,
    )
    text = re.sub(
        r'(?i)(\b(?:proxy-)?authorization\s*:\s*)(?:AWS4-HMAC-SHA256|Digest)\s+[^\r\n]+',
        r'\g<1>[REDACTED]', text,
    )
    text = _CREDENTIAL_URL.sub(r'\g<prefix>[REDACTED]', text)
    for pattern in _BASELINE_PATTERNS:
        if pattern.search(text):
            enclosing = _enclosing_quotes(text)
            text = pattern.sub(lambda match: _redact_baseline(match, enclosing), text)
    text = _SLASHED_CREDENTIAL_URL.sub(r'\g<prefix>[REDACTED]', text)
    for pattern, whole_argument in _VALUE_PATTERNS:
        for _ in range(8 if pattern is _COMMAND_OPTION else 1):
            unchanged = text
            text = _redact_values(text, pattern, whole_argument, quoted)
            if text == unchanged:
                break
    text = _TOKEN_URL.sub(r'\g<prefix>[REDACTED]', text)
    text = _HIGH_CONFIDENCE_KEYS.sub("[REDACTED-KEY]", text)
    text = _restore(text, set_aside, words)
    if set_aside.check_joined and depth < _MAX_DEPTH:
        text = _redact_joined_words(text, set_aside, depth)
    return _restore(text, set_aside, first)


def redact_secrets(text: str) -> str:
    return _RESERVED.sub("", _redact(_RESERVED.sub("", text), False, _SetAside(), 0))


def redact_aliases(text: str) -> str:
    """Redact each line of `alias` output by itself, and drop a last one that was cut off."""
    parts = []
    start = 0
    while start < len(text) and (match := _ALIAS.match(text, start)):
        parts.append(redact_secrets(match[0]))
        start = match.end()
    if not _CUT_ALIAS.match(text, start):
        parts.append(redact_secrets(text[start:]))
    return "".join(parts)


def has_secrets(text: str) -> bool:
    return redact_secrets(text) != text


def cmd_secrets_detect() -> None:
    raise SystemExit(0 if has_secrets(sys.stdin.read()) else 1)


def cmd_secrets_redact() -> None:
    sys.stdout.write(redact_secrets(sys.stdin.read()))
