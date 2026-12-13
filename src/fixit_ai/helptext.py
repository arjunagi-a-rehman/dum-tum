import re
import sys

def _help_option_declaration(line: str):
    stripped = line.lstrip(" \t")
    if not re.match(r"^--?[A-Za-z0-9]", stripped):
        return None
    head = re.split(r"(?: {2,}|\t+)", stripped, maxsplit=1)[0]
    declared = re.findall(r"(?<![A-Za-z0-9_-])--?[A-Za-z0-9][A-Za-z0-9_-]*", head)
    if not declared:
        return None
    if len(declared) > 1 and "," not in head:
        return None
    remainder = re.sub(
        r"(?<![A-Za-z0-9_-])--?[A-Za-z0-9][A-Za-z0-9_-]*", "", head
    )
    remainder = re.sub(r"<[^>]*>|\[[^\]]*\]|\b[A-Z][A-Z0-9_-]*\b", "", remainder)
    if remainder.replace(",", "").strip():
        return None
    indent = len(line[: len(line) - len(stripped)].expandtabs(8))
    return indent, set(declared)


def cmd_help_options(options: list) -> int:
    lines = sys.stdin.read().splitlines()
    declared_lines = []
    declarations_by_line = {}
    section = ""
    for index, line in enumerate(lines):
        stripped = line.strip()
        if line == line.lstrip(" \t") and stripped.endswith(":"):
            section = stripped[:-1].lower()
        declaration = _help_option_declaration(line)
        if declaration is not None and not section.startswith("example"):
            declared_lines.append((line, declaration))
            declarations_by_line[index] = declaration
    if not declared_lines:
        return 1
    base_indent = min(indent for _, (indent, _) in declared_lines)
    allowed_indents = {base_indent}
    if any(
        indent == base_indent and re.match(r"^\s*-[A-Za-z0-9]\s*,", line)
        for line, (indent, _) in declared_lines
    ):
        allowed_indents.add(base_indent + 4)

    blocks = []
    current_lines = []
    current_options = set()
    for index, line in enumerate(lines):
        declaration = declarations_by_line.get(index)
        if declaration is not None:
            if current_lines:
                blocks.append((current_options, "\n".join(current_lines)))
            if declaration[0] in allowed_indents:
                current_options = declaration[1]
                current_lines = [line.strip()]
            else:
                current_options = set()
                current_lines = []
        elif current_lines and (line.startswith(" ") or line.startswith("\t")):
            current_lines.append(line.strip())
        elif current_lines:
            blocks.append((current_options, "\n".join(current_lines)))
            current_options = set()
            current_lines = []
    if current_lines:
        blocks.append((current_options, "\n".join(current_lines)))

    for requirement in options:
        option, separator, value = requirement.partition("=")
        candidates = [text for declared, text in blocks if option in declared]
        if not candidates:
            return 1
        if separator:
            value_re = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(value)}(?![A-Za-z0-9_-])")
            if not any(value_re.search(block) for block in candidates):
                return 1
    return 0
