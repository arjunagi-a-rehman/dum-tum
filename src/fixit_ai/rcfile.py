import re
import sys

def _shell_literal(text: str, start: int) -> str:
    value = []
    index = start
    while index < len(text):
        char = text[index]
        if char == "\n":
            break
        if char == "'":
            end = text.find("'", index + 1)
            if end < 0:
                break
            value.append(text[index + 1:end])
            index = end + 1
            continue
        if char == "\\" and index + 1 < len(text):
            value.append(text[index + 1])
            index += 2
            continue
        if char == '"':
            index += 1
            while index < len(text) and text[index] != '"':
                if text[index] == "\\" and index + 1 < len(text):
                    if text[index + 1] in '\\"$`':
                        index += 1
                value.append(text[index])
                index += 1
            index += index < len(text)
            continue
        value.append(char)
        index += 1
    return "".join(value)


def rc_export_value(text: str, name: str) -> str:
    begin = "# >>> fixit.zsh >>>"
    end = "# <<< fixit.zsh <<<"
    lines = text.splitlines()
    starts = [index for index, line in enumerate(lines) if line == begin]
    ends = [index for index, line in enumerate(lines) if line == end]
    if len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0]:
        return ""
    text = "\n".join(lines[starts[0] + 1:ends[0]])
    pattern = re.compile(r"(?m)^[ \t]*export[ \t]+" + re.escape(name) + r"=")
    quote = None
    escaped = False
    escaped_outside = False
    line_start = True
    index = 0
    while index < len(text):
        if line_start and quote is None:
            match = pattern.match(text, index)
            if match:
                return _shell_literal(text, match.end())
        char = text[index]
        if quote == "'":
            if char == "'":
                quote = None
        elif quote == '"':
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quote = None
        elif escaped_outside:
            escaped_outside = False
        elif char == "\\":
            escaped_outside = True
        elif char in "'\"":
            quote = char
        elif char == "#" and line_start:
            newline = text.find("\n", index)
            if newline < 0:
                break
            index = newline
            char = "\n"
        line_start = char == "\n" or (line_start and char in " \t")
        index += 1
    return ""


def cmd_rc_value(name: str, path: str) -> None:
    try:
        with open(path, encoding="utf-8", errors="replace") as rc_file:
            value = rc_export_value(rc_file.read(), name)
    except OSError:
        return
    sys.stdout.write(value)
