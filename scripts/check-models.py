#!/usr/bin/env python3
import argparse
import collections
import concurrent.futures
import datetime
import html
import html.parser
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


EXIT_OK = 0
EXIT_RETIRED = 1
EXIT_UNVERIFIED = 2

WARNING_DAYS = 45
ATTEMPTS = 3
SOCKET_TIMEOUT = 10
SOURCE_DEADLINE = 40
MAX_BYTES = 20 * 1024 * 1024

PROVIDERS = ("openrouter", "openai", "anthropic", "gemini")
SOURCES = {
    "openrouter": "https://openrouter.ai/api/v1/models",
    "openai": "https://developers.openai.com/api/docs/deprecations.md",
    "anthropic": "https://platform.claude.com/docs/en/about-claude/model-deprecations.md",
    "gemini": "https://aistudio.google.com/docs/deprecations.md.txt",
}
CONTRACT = (
    ("default", "src/fixit-common.sh", "_fx_default_model"),
    ("menu", "install.sh", "suggested_models"),
)

MODEL_ID = re.compile(r"~?[A-Za-z0-9][A-Za-z0-9._:/-]*")
DATE_FORMATS = ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%B %Y", "%b %Y")
NO_DATE = {"n/a", "to be announced", "no shutdown date announced"}
SEVERITY = ("ok", "unverified", "shutting down", "missing", "retired")

Finding = collections.namedtuple("Finding", "provider model roles status detail")
Row = collections.namedtuple("Row", "model state shutdown")


class ContractError(Exception):
    pass


class FetchError(Exception):
    pass


class FormatError(Exception):
    pass


def clean(text):
    return " ".join(re.sub(r"[^A-Za-z0-9 ,-]+", " ", str(text)).split())[:80]


def extract_function(text, name):
    match = re.search(rf"(?ms)^{re.escape(name)}\(\) \{{\n.*?^\}}$", text)
    if not match:
        raise ContractError(f"function {name} not found")
    return match.group(0)


def evaluate_function(function, name, provider):
    try:
        result = subprocess.run(
            ["bash", "--noprofile", "--norc", "-c", f'set -u\n{function}\n{name} "$1"', name, provider],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C"},
            timeout=10,
            universal_newlines=True,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ContractError(f"{name} {provider} could not run: {type(error).__name__}")
    if result.returncode != 0 or result.stderr:
        raise ContractError(f"{name} {provider} failed with exit {result.returncode}")
    models = result.stdout.split("\n")
    if models[-1] == "":
        models.pop()
    if not models:
        raise ContractError(f"{name} {provider} printed no model ids")
    for model in models:
        if not MODEL_ID.fullmatch(model):
            raise ContractError(f"{name} {provider} printed something that is not a model id")
    return models


def collect_models(root):
    shipped = {provider: {} for provider in PROVIDERS}
    for role, path, name in CONTRACT:
        try:
            text = (Path(root) / path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise ContractError(f"{path} could not be read: {type(error).__name__}")
        function = extract_function(text, name)
        for provider in PROVIDERS:
            models = evaluate_function(function, name, provider)
            if role == "default" and len(models) != 1:
                raise ContractError(f"{name} {provider} printed {len(models)} ids instead of one")
            for model in models:
                roles = shipped[provider].setdefault(model, [])
                if role not in roles:
                    roles.append(role)
    return shipped


def download(url, deadline):
    request = urllib.request.Request(url, headers={"User-Agent": "model-retirement-check"})
    chunks = []
    size = 0
    with urllib.request.urlopen(request, timeout=SOCKET_TIMEOUT) as response:
        if not response.geturl().startswith("https://"):
            raise FetchError("redirected away from https")
        while True:
            chunk = response.read1(65536)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
            if size > MAX_BYTES:
                raise FetchError("response is too large")
            if time.monotonic() > deadline:
                raise FetchError("response took too long")
        if response.length:
            raise http.client.IncompleteRead(b"", response.length)
    return b"".join(chunks).decode("utf-8", "replace")


def fetch(url):
    deadline = time.monotonic() + SOURCE_DEADLINE
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return download(url, deadline)
        except urllib.error.HTTPError as error:
            reason = f"HTTP {error.code}"
            error.close()
            if error.code not in (408, 429) and error.code < 500:
                raise FetchError(reason)
        except (OSError, http.client.HTTPException) as error:
            reason = f"{type(error).__name__} {clean(getattr(error, 'reason', ''))}".strip()
        if attempt == ATTEMPTS or time.monotonic() + attempt > deadline:
            raise FetchError(f"{reason} after {attempt} attempts")
        time.sleep(attempt)


class TableParser(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self.cell = []
        elif tag == "code" and self.cell is not None:
            self.cell.append("`")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            if self.rows:
                self.rows[-1].append("".join(self.cell))
            self.cell = None
        elif tag == "code" and self.cell is not None:
            self.cell.append("`")

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


def html_tables(text):
    for table in re.findall(r"(?is)<table\b.*?</table\s*>", text):
        parser = TableParser()
        parser.feed(table)
        parser.close()
        yield [row for row in parser.rows if row]


def markdown_tables(text):
    table = []
    for line in text.splitlines() + [""]:
        line = line.strip()
        if line.startswith("|"):
            table.append(re.split(r"(?<!\\)\|", line.strip("|")))
        elif table:
            yield [row for row in table if not all(re.fullmatch(r"\s*:?-+:?\s*", cell) for cell in row)]
            table = []


def plain(cell):
    cell = re.sub(r"<[^>]*>", "", cell)
    cell = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", cell)
    return " ".join(cell.replace("*", "").split())


def cell_models(cell):
    models = re.findall(r"`([^`]+)`", cell) or [cell]
    return [model.strip() for model in models if MODEL_ID.fullmatch(model.strip())]


def mentions(cell, model):
    return re.search(rf"(?<![\w.-]){re.escape(model)}(?![\w-]|\.\w)", cell, re.I) is not None


def table_entries(text, model_header, date_header, state_header=None):
    entries = []
    for table in list(markdown_tables(text)) + list(html_tables(text)):
        if not table:
            continue
        headers = [plain(cell).lower() for cell in table[0]]
        columns = []
        for wanted in (model_header, date_header, state_header):
            found = [index for index, header in enumerate(headers) if wanted and header.startswith(wanted)]
            columns.append(found[0] if found else None)
        model_column, date_column, state_column = columns
        if model_column is None or date_column is None or (state_header and state_column is None):
            continue
        for cells in table[1:]:
            cells = [plain(cell) for cell in cells] + [""] * (len(headers) - len(cells))
            if re.match(r"[^`]*\bfine-tuning\b", cells[model_column], re.I):
                continue
            state = cells[state_column].lower() if state_header else ""
            entries.append((cells[model_column], state, cells[date_column]))
    return entries


def entry_rows(entries):
    return [Row(model, state, shutdown) for cell, state, shutdown in entries for model in cell_models(cell)]


def model_rows(text, model_header, date_header, state_header=None):
    return entry_rows(table_entries(text, model_header, date_header, state_header))


def parse_date(text):
    for date_format in DATE_FORMATS:
        try:
            return datetime.datetime.strptime(text, date_format).date()
        except ValueError:
            pass
    return None


def judge_date(text, today):
    if text.lower() in NO_DATE or text.lower().startswith("not sooner than "):
        return "ok", "no shutdown scheduled"
    date = parse_date(text)
    if date is None:
        return "unverified", f"unrecognized shutdown date: {clean(text) or 'empty'}"
    days = (date - today).days
    if days <= 0:
        return "retired", f"shut down on {date}"
    if days <= WARNING_DAYS:
        return "shutting down", f"shuts down on {date}, in {days} days"
    return "ok", f"shuts down on {date}, in {days} days"


def judge_row(row, today):
    status, detail = judge_date(row.shutdown, today)
    if row.state == "retired":
        return "retired", f"listed as retired, {detail}" if status == "retired" else "listed as retired"
    if row.state not in ("", "active", "legacy", "deprecated"):
        return "unverified", f"unrecognized state: {clean(row.state)}"
    if row.state == "deprecated":
        detail = f"deprecated, {detail}"
    return status, detail


def worst(results):
    return max(results, key=lambda result: SEVERITY.index(result[0]))


def require(condition, message):
    if not condition:
        raise FormatError(message)


def check_openrouter(text, models, today):
    try:
        entries = json.loads(text)["data"]
        listed = {entry["id"]: entry for entry in entries}
    except (ValueError, KeyError, TypeError):
        raise FormatError("model list is not in the expected JSON shape")
    require(len(listed) >= 50, f"model list has only {len(listed)} entries")
    results = {}
    for model in models:
        entry = listed.get(model)
        if entry is None:
            results[model] = ("missing", "not in the public model list")
        elif "expiration_date" not in entry:
            results[model] = ("unverified", "entry has no expiration_date field")
        elif entry["expiration_date"] is None:
            results[model] = ("ok", "listed, no expiration date")
        else:
            results[model] = judge_date(str(entry["expiration_date"]), today)
    return results


def check_openai(text, models, today):
    entries = table_entries(text, "affected model", "shutdown date")
    rows = entry_rows(entries)
    dates = [parse_date(row.shutdown) for row in rows]
    require(len(rows) >= 20, f"deprecation tables have only {len(rows)} model ids")
    require(any(date and date <= today for date in dates), "no past shutdowns found")
    require(any(date and date > today for date in dates), "no upcoming shutdowns found")
    for cell, _, shutdown in entries:
        date = parse_date(shutdown)
        require(cell_models(cell) or not date or date <= today, "an upcoming shutdown has no readable model id")
    results = {}
    for model in models:
        matches = [judge_row(row, today) for row in rows if row.model == model]
        if matches:
            results[model] = worst(matches)
        elif any(mentions(cell, model) for cell, _, _ in entries):
            results[model] = ("unverified", "named in a deprecation row that could not be read")
        else:
            results[model] = ("ok", "not listed as deprecated")
    return results


def check_anthropic(text, models, today):
    rows = model_rows(text, "api model name", "tentative retirement date", "current state")
    states = {row.state for row in rows}
    require(len(rows) >= 5, f"model status table has only {len(rows)} model ids")
    require("active" in states, "no active models found")
    results = {}
    for model in models:
        matches = [row for row in rows if row.model == model]
        if not matches:
            dated = [row for row in rows if re.fullmatch(re.escape(model) + r"-\d{8}", row.model)]
            matches = sorted(dated, key=lambda row: row.model)[-1:]
        if matches:
            results[model] = worst([judge_row(row, today) for row in matches])
        else:
            results[model] = ("missing", "not in the model status table")
    return results


def check_gemini(text, models, today):
    rows = model_rows(text, "model", "shutdown date")
    judged = [judge_row(row, today)[0] for row in rows]
    require(len(rows) >= 10, f"deprecation tables have only {len(rows)} model ids")
    require("ok" in judged, "no live models found")
    results = {}
    for model in models:
        matches = [judge_row(row, today) for row in rows if row.model == model]
        if matches:
            results[model] = worst(matches)
        elif model.endswith("-latest"):
            results[model] = ("ok", "alias, not tracked by the deprecations page")
        else:
            results[model] = ("missing", "not on the deprecations page")
    return results


CHECKS = {
    "openrouter": check_openrouter,
    "openai": check_openai,
    "anthropic": check_anthropic,
    "gemini": check_gemini,
}


def check_provider(provider, models, today, fetcher):
    try:
        results = CHECKS[provider](fetcher(SOURCES[provider]), models, today)
    except FetchError as error:
        results = {model: ("unverified", f"fetch failed: {error}") for model in models}
    except FormatError as error:
        results = {model: ("unverified", f"source format changed: {error}") for model in models}
    except Exception as error:
        results = {model: ("unverified", f"check crashed: {type(error).__name__}") for model in models}
    return [Finding(provider, model, ", ".join(roles), *results[model]) for model, roles in models.items()]


def check_all(shipped, today, fetcher):
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(PROVIDERS)) as pool:
        jobs = [pool.submit(check_provider, provider, shipped[provider], today, fetcher) for provider in PROVIDERS]
        return [finding for job in jobs for finding in job.result()]


def exit_code(findings):
    statuses = {finding.status for finding in findings}
    if statuses & {"retired", "missing", "shutting down"}:
        return EXIT_RETIRED
    if statuses != {"ok"}:
        return EXIT_UNVERIFIED
    return EXIT_OK


VERDICTS = {
    EXIT_OK: "All shipped model ids are available.",
    EXIT_RETIRED: "Some shipped model ids are retired, missing, or about to shut down.",
    EXIT_UNVERIFIED: "Could not verify every shipped model id. This is not a pass.",
}


def markdown_cell(text):
    return html.escape(text).replace("|", "&#124;").replace("`", "&#96;").replace("\n", " ")


def write_summary(path, code, findings, problem):
    lines = ["## Shipped model check", "", VERDICTS[code], ""]
    if problem:
        lines += [markdown_cell(problem), ""]
    if findings:
        lines += ["| Provider | Model | Used as | Status | Detail |", "| --- | --- | --- | --- | --- |"]
        for finding in findings:
            status = "could not verify" if finding.status == "unverified" else finding.status
            cells = (finding.provider, finding.model, finding.roles, status, finding.detail)
            lines.append("| " + " | ".join(markdown_cell(cell) for cell in cells) + " |")
        lines.append("")
    with open(path, "a", encoding="utf-8") as summary:
        summary.write("\n".join(lines) + "\n")


def main(argv=None, today=None, fetcher=fetch):
    parser = argparse.ArgumentParser(description="Check that every model id dum-tum ships is still available.")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]), help="repository to check")
    options = parser.parse_args(argv)
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    findings = []
    problem = ""
    try:
        findings = check_all(collect_models(options.root), today, fetcher)
        code = exit_code(findings)
    except ContractError as error:
        problem = f"Could not collect the shipped model ids: {error}"
        code = EXIT_UNVERIFIED
    for finding in findings:
        label = "could not verify" if finding.status == "unverified" else finding.status
        print(f"{label:<17}{finding.provider:<11} {finding.model} ({finding.roles}): {finding.detail}")
    if problem:
        print(problem)
    print(VERDICTS[code])
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        try:
            write_summary(summary, code, findings, problem)
        except OSError as error:
            print(f"Could not write the job summary: {type(error).__name__}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
