import os
import re
import shutil
import unicodedata

HEADS = {
    "find", "ls", "cd", "cat", "grep", "rg", "fd", "mdfind", "locate", "open", "git",
    "npm", "brew", "echo", "pwd", "mkdir", "cp", "mv", "rm", "head", "tail", "wc", "du",
    "df", "ps", "curl", "ssh", "tar", "python", "python3", "node", "docker", "sed",
    "awk", "chmod", "touch", "which", "where", "type", "tree", "bat", "eza", "clear",
    "gls", "mdls", "xargs", "sort", "uniq", "zip", "unzip", "kill", "scp", "kubectl",
    "date", "whoami", "uname", "id", "true", "false", "history", "jobs", "fg", "bg",
    "sudo", "env", "source", "jq", "make", "go", "gh", "aws", "gcloud", "az", "helm",
    "cargo", "pip", "pip3", "yarn", "pnpm", "terraform", "systemctl", "apt", "apt-get",
    "dnf", "pacman", "gem", "bundle", "composer",
}

PROSE = re.compile(
    r"^(we |i |the |this |output|i.ll |i will|i need|presumably|"
    r"common |also |but |so |keep |reply |here |just |use )",
    re.I,
)

def head_of(s: str) -> str:
    """Return the command head of a line, stripping sudo and path prefixes."""
    s = s.strip()
    if s.startswith("sudo "):
        s = s[5:].lstrip()
    return s.split()[0].split("/")[-1] if s else ""


def normalize_command(s: str) -> str:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "`\"'":
        s = s[1:-1].strip()
    return s


def is_command(s: str) -> bool:
    """Return whether a line begins with a plausible installed or known command."""
    s = normalize_command(s)
    if not s or s.startswith("http") or s.startswith("#") or PROSE.match(s):
        return False
    if not re.match(r"^[a-zA-Z0-9_./~+-]+(?:\s|$)", s):
        return False
    head = head_of(s)
    return head in os.environ.get("FX_COMMAND_NAMES", "").splitlines() or head in HEADS or shutil.which(head) is not None or s.startswith(("./", "../", "/", "~/"))


def extract(t: str) -> str:
    """Pull the single most plausible shell command out of free-form LLM text."""
    if not t:
        return ""
    t = re.sub(r"^```(?:\w+)?\s*", "", t.strip())
    t = re.sub(r"\s*```$", "", t).strip()
    lines = [ln.strip() for ln in t.splitlines() if ln.strip()]
    for i, ln in enumerate(lines):
        if not ln.startswith("# DANGER:"):
            continue
        if i + 1 >= len(lines) or lines[i + 1].startswith("# DANGER:"):
            return ""
        command = normalize_command(lines[i + 1])
        return f"{ln}\n{command}" if is_command(command) else ""
    for c in reversed(re.findall(r"`([^`\n]+)`", t)):
        c = normalize_command(c)
        if is_command(c):
            return c
    for raw_line in lines:
        if raw_line.startswith("```"):
            continue
        ln = normalize_command(raw_line)
        if ln.startswith("#") or PROSE.match(ln):
            continue
        if is_command(ln):
            return ln
    return ""

def safe_terminal_text(text: str) -> str:
    return "".join(
        char if char in "\n\t" or not unicodedata.category(char).startswith("C")
        else (f"\\x{ord(char):02x}" if ord(char) < 256 else f"\\u{ord(char):04x}")
        for char in text
    )


def command_is_display_safe(text: str) -> bool:
    lines = text.split("\n")
    if len(lines) > 1 and not (len(lines) == 2 and lines[0].startswith("# DANGER:")):
        return False
    if not text or any(unicodedata.category(char).startswith("C")
                       for char in text if char != "\n"):
        return False
    for index, char in enumerate(text):
        if char != "!":
            continue
        preceding = index - 1
        while preceding >= 0 and text[preceding] == "\\":
            preceding -= 1
        if (index - preceding - 1) % 2:
            continue
        following = text[index + 1:index + 2]
        if following and not following.isspace() and following != "=":
            return False
    return True
