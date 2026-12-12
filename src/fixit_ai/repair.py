import os
import re
import shlex
import sys

from .shellwords import shell_words

def _distance(left: str, right: str) -> int:
    if abs(len(left) - len(right)) > 2:
        return 99
    rows = [[0] * (len(right) + 1) for _ in range(len(left) + 1)]
    for row in range(len(left) + 1):
        rows[row][0] = row
    for column in range(len(right) + 1):
        rows[0][column] = column
    for row in range(1, len(left) + 1):
        for column in range(1, len(right) + 1):
            cost = left[row - 1].lower() != right[column - 1].lower()
            rows[row][column] = min(
                rows[row - 1][column] + 1,
                rows[row][column - 1] + 1,
                rows[row - 1][column - 1] + cost,
            )
            if (row > 1 and column > 1
                    and left[row - 1].lower() == right[column - 2].lower()
                    and left[row - 2].lower() == right[column - 1].lower()):
                rows[row][column] = min(rows[row][column], rows[row - 2][column - 2] + 1)
    return rows[-1][-1]


def _repair_candidates(cwd: str) -> list:
    candidates = []
    try:
        first_level = list(os.scandir(cwd))
    except OSError:
        return candidates
    for entry in first_level:
        if entry.name.startswith(".git"):
            continue
        candidates.append(entry.name)
        if not entry.is_dir(follow_symlinks=False):
            continue
        try:
            candidates.extend(f"{entry.name}/{child.name}" for child in os.scandir(entry.path)
                              if not child.name.startswith(".git"))
        except OSError:
            pass
    return candidates


def repair_failed_line(line: str, safe_heads: list, candidates=None, cwd: str = "."):
    tokens = shell_words(line)
    head = ""
    has_assignments = False
    arguments = []
    for token in tokens:
        kind, _, _, value, literal = token
        if kind == "operator":
            if value[0] in "|&;()" or value == "\n":
                break
            continue
        if not head:
            if not literal:
                return None
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", value):
                has_assignments = True
                continue
            head = value
            continue
        arguments.append(token)
    if head not in safe_heads:
        return None

    choices = _repair_candidates(cwd) if candidates is None else candidates
    for _, start, end, value, literal in arguments:
        if not literal or not value or value.startswith("-") or "\t" in value or "\n" in value:
            continue
        if os.path.exists(os.path.join(cwd, value)):
            continue
        best = ""
        best_distance = 99
        for candidate in choices:
            if "\t" in candidate or "\n" in candidate:
                continue
            distance = _distance(value, candidate)
            if distance < best_distance or (
                    distance == best_distance and best and len(candidate) < len(best)):
                best = candidate
                best_distance = distance
        if not best or best_distance > 2 or best_distance * 2 >= len(value) + 2:
            continue
        if best.startswith("-") or not re.fullmatch(r"[A-Za-z0-9_./+-]+", best):
            return "edit", value, best, line
        raw_word = line[start:end]
        if raw_word.count(value) != 1:
            return "edit", value, best, line
        if raw_word == '"' + value + '"':
            replacement = '"' + re.sub(r'([\\"$`])', r'\\\1', best) + '"'
        elif raw_word == "'" + value + "'":
            replacement = "'" + best.replace("'", "'\\''") + "'"
        elif raw_word == value:
            replacement = shlex.quote(best)
        else:
            return "edit", value, best, line
        repaired = line[:start] + replacement + line[end:]
        if not has_assignments and not re.search(r'''['"\\|&;<>()$`*?\[\]{}#!~\n]''', repaired):
            return "argv", value, best, repaired
        return "run", value, best, repaired
    return None


def cmd_repair_line() -> None:
    repaired = repair_failed_line(sys.stdin.read(), sys.argv[2:])
    if repaired:
        print("\t".join(repaired))
