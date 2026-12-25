import json
import os
import re

from .secrets import redact_aliases, redact_secrets

def cmd_payload() -> None:
    payload = {"os": os.uname().sysname, "shell": os.environ.get("FX_SHELL_NAME", ""),
               "task": redact_secrets(os.environ.get("FX_TASK", ""))}
    context = {"cwd": redact_secrets(os.getcwd()), "entries": [],
               "project": proj_hints(),
               "aliases": redact_aliases(os.environ.get("FX_ALIAS_HINTS", "")[:3000])}
    with os.scandir() as entries:
        for entry in entries:
            context["entries"].append(redact_secrets(entry.name))
            if len(context["entries"]) >= 20:
                break
    payload["untrusted_context"] = context
    print(json.dumps(payload, ensure_ascii=True))

PROJECT_MARKERS = (
    "docker-compose.yml", "docker-compose.yaml", "requirements.txt", "pyproject.toml",
    "go.mod", "Cargo.toml", "Gemfile", "manage.py", "composer.json",
)


def proj_hints(cwd: str = ".") -> list:
    """Compact facts about the project in cwd that help pick the right command."""
    hints = []
    pkg = os.path.join(cwd, "package.json")
    if os.path.isfile(pkg) and not os.path.islink(pkg):
        try:
            with open(pkg, encoding="utf-8") as fh:
                scripts = (json.loads(fh.read(1024 * 1024)).get("scripts") or {})
        except Exception:
            scripts = {}
        if scripts:
            names = [name for name in scripts if isinstance(name, str) and
                     re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}", name)][:12]
            if names:
                hints.append("package.json scripts: " + ", ".join(names))
    mk = os.path.join(cwd, "Makefile")
    if os.path.isfile(mk) and not os.path.islink(mk):
        try:
            with open(mk, encoding="utf-8", errors="replace") as fh:
                raw = fh.read(1024 * 1024)
            targets = [t for t in re.findall(r"^([a-zA-Z0-9_.-]+):", raw, re.M)
                       if not t.startswith(".")]
            targets = list(dict.fromkeys(targets))[:12]
        except Exception:
            targets = []
        if targets:
            hints.append("make targets: " + ", ".join(targets))
    found = [m for m in PROJECT_MARKERS if os.path.isfile(os.path.join(cwd, m))]
    if found:
        hints.append("project files: " + ", ".join(found))
    return hints


def cmd_proj() -> None:
    print("\n".join(proj_hints()))
