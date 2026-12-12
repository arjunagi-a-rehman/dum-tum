def _skip_balanced(line: str, index: int, opener: str, closer: str) -> int:
    depth = 1
    quote = ""
    while index < len(line) and depth:
        char = line[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in "'\"`":
            quote = char
        elif char == "\\":
            index += 2
            continue
        elif char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
        index += 1
    return index


def _skip_dollar(line: str, index: int) -> int:
    index += 1
    if index >= len(line):
        return index
    if line[index] == "(":
        return _skip_balanced(line, index + 1, "(", ")")
    if line[index] == "{":
        return _skip_balanced(line, index + 1, "{", "}")
    if line[index].isalpha() or line[index] == "_":
        index += 1
        while index < len(line) and (line[index].isalnum() or line[index] == "_"):
            index += 1
        return index
    return index + 1


def shell_words(line: str) -> list:
    words = []
    index = 0
    while index < len(line):
        if line[index] == "\n":
            words.append(("operator", index, index + 1, "\n", False))
            index += 1
            continue
        if line[index].isspace():
            index += 1
            continue
        if line[index] == "#":
            break
        if line[index] in "|&;<>()":
            start = index
            char = line[index]
            index += 1
            while index < len(line) and line[index] == char:
                index += 1
            words.append(("operator", start, index, line[start:index], False))
            continue

        start = index
        value = []
        literal = True
        while index < len(line):
            char = line[index]
            if char == "\n" or char.isspace() or char in "|&;<>()":
                break
            if char == "'":
                end = line.find("'", index + 1)
                if end < 0:
                    literal = False
                    index = len(line)
                    break
                value.append(line[index + 1:end])
                index = end + 1
                continue
            if char == '"':
                index += 1
                closed = False
                while index < len(line):
                    char = line[index]
                    if char == '"':
                        index += 1
                        closed = True
                        break
                    if char == "$":
                        literal = False
                        index = _skip_dollar(line, index)
                        continue
                    if char == "`":
                        literal = False
                        end = index + 1
                        while end < len(line):
                            if line[end] == "\\":
                                end += 2
                            elif line[end] == "`":
                                end += 1
                                break
                            else:
                                end += 1
                        index = end
                        continue
                    if char == "\\" and index + 1 < len(line):
                        value.append(line[index + 1])
                        index += 2
                        continue
                    value.append(char)
                    index += 1
                if not closed:
                    literal = False
                continue
            if char == "$":
                literal = False
                index = _skip_dollar(line, index)
                continue
            if char == "`":
                literal = False
                end = index + 1
                while end < len(line):
                    if line[end] == "\\":
                        end += 2
                    elif line[end] == "`":
                        end += 1
                        break
                    else:
                        end += 1
                index = end
                continue
            if char == "\\" and index + 1 < len(line):
                value.append(line[index + 1])
                index += 2
                continue
            if char in "*?[{}]":
                literal = False
            value.append(char)
            index += 1
        words.append(("word", start, index, "".join(value), literal))
    return words
