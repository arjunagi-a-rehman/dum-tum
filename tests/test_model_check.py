import contextlib
import datetime
import http.client
import importlib.util
import io
import json
import os
import re
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("check_models", ROOT / "scripts/check-models.py")
check_models = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check_models)

TODAY = datetime.date(2026, 12, 24)

DEFAULTS = """before() {
  :
}
_fx_default_model() {
  case "$1" in
    openrouter) printf '%s\\n' 'vendor/live' ;;
    openai) printf '%s\\n' 'gpt-live' ;;
    anthropic) printf '%s\\n' 'claude-live-5' ;;
    gemini) printf '%s\\n' 'gemini-flash-latest' ;;
  esac
}
exit 9
"""
MENUS = """exit 9
suggested_models() {
  case "$1" in
    openrouter) printf '%s\\n' 'vendor/live' '~vendor/live-latest' ;;
    openai) printf '%s\\n' 'gpt-live' 'gpt-other' ;;
    anthropic) printf '%s\\n' 'claude-live-5' ;;
    gemini) printf '%s\\n' 'gemini-flash-latest' 'gemini-live' ;;
  esac
}
"""

ANTHROPIC = """## Model status

| API model name | Current state | Deprecated | Tentative retirement date |
| :---- | :---- | :---- | :---- |
| claude-live-5 | Active | N/A | Not sooner than November 9, 2027 |
| claude-overdue-4-20251001 | Active | N/A | Not sooner than October 15, 2026 |
| claude-unscheduled | Deprecated | June 9, 2026 | To be announced |
| claude-soon-4-5-20251101 | Deprecated | November 23, 2026 | January 22, 2027 |
| claude-later-4-20250601 | Deprecated | December 1, 2026 | June 1, 2027 |
| claude-old-4-5-20250929 | Retired | September 30, 2026 | November 30, 2026 |
| claude-moved-3-20240620 | Retired | August 13, 2025 | October 28, 2025 |
| claude-moved-3-20241022 | Active | N/A | Not sooner than October 15, 2027 |
| claude-odd-state | Paused | N/A | Not sooner than October 15, 2027 |
| claude-odd-date | Deprecated | June 9, 2026 | Early <b>next</b> year |

| Retirement date | Deprecated model | Recommended replacement |
| ----- | ----- | ----- |
| November 30, 2026 | `claude-old-4-5-20250929` | `claude-live-5` |
"""

OPENAI = """## Upcoming deprecations

| Shutdown date    | Affected model | Status | Recommended replacement | Notice date |
| ---------------- | -------------- | ------ | ----------------------- | ----------- |
| **Jan 14, 2027** | <a id="2026-10-14-x"></a>`gpt-soon`, `gpt-soon-2024-07-18` | Deprecated | `gpt-live` | Oct 14, 2026 |
| **Apr 1, 2027**  | `gpt-later` | Deprecated | `gpt-live` | Oct 1, 2026 |

## Past deprecations

| Shutdown date | Affected model or feature | Listed replacement | Notice date |
| ------------- | ------------------------- | ------------------ | ----------- |
| **Dec 11, 2026** | `gpt-old`, `gpt-old-2025-08-07` | `gpt-live` | Jun 11, 2026 |
| **Oct 28, 2024** | New fine-tuning training on `gpt-live` | `gpt-other` | Aug 29, 2024 |
| **Jun 13, 2024** Earliest estimate | `gpt-estimate` | `gpt-live` | Jun 13, 2023 |
""" + "".join(f"| **Jan 4, 2024** | `text-old-{number}` | `gpt-live` | Jul 6, 2023 |\n" for number in range(20))


def gemini_table(rows):
    body = "".join(
        "<tr>\n" + "".join(f"<td>\n\n{cell}\n\n</td>\n" for cell in row) + "</tr>\n" for row in rows
    )
    head = "".join(
        f"<th>\n\n{name}\n\n</th>\n"
        for name in ("Model", "Release date", "Shutdown date", "Recommended replacement")
    )
    return f"<table>\n<thead>\n<tr>\n{head}</tr>\n</thead>\n<tbody>\n{body}</tbody>\n</table>\n"


GEMINI = "# Gemini deprecations\n\n" + gemini_table([
    ("`gemini-live`", "September 2, 2026", "No shutdown date announced", ""),
    ("`gemini-routed`", "August 13, 2026", "N/A", "`gemini-live`"),
    ("[`gemini-linked`](/docs/models/gemini-linked)", "August 2026", "No shutdown date announced", ""),
    ("`gemini-later`", "May 7, 2026", "May 7, 2027", "`gemini-live`"),
]) + "### Deprecated models\n\n" + gemini_table([
    ("`gemini-old`", "June 17, 2025", "December 1, 2026", "`gemini-live`"),
    ("`gemini-soon`", "May 20, 2025", "January 30, 2027", "`gemini-live`"),
] + [(f"`gemini-old-{number}`", "", "June 1, 2026", "`gemini-live`") for number in range(8)])

OPENROUTER = json.dumps({"data": [
    {"id": "vendor/live", "expiration_date": None},
    {"id": "~vendor/live-latest", "expiration_date": None},
    {"id": "vendor/soon", "expiration_date": "2027-02-07"},
    {"id": "vendor/later", "expiration_date": "2027-02-08"},
    {"id": "vendor/today", "expiration_date": "2026-12-24"},
    {"id": "vendor/odd", "expiration_date": 1798761600},
    {"id": "vendor/renamed", "expires": "2026-12-28"},
] + [{"id": f"vendor/filler-{number}", "expiration_date": None} for number in range(50)]})

PAGES = {"openrouter": OPENROUTER, "openai": OPENAI, "anthropic": ANTHROPIC, "gemini": GEMINI}


def statuses(provider, text, *models):
    shipped = {model: ["menu"] for model in models}
    findings = check_models.check_provider(provider, shipped, TODAY, lambda url: text)
    return {finding.model: finding.status for finding in findings}


class SourceTest(unittest.TestCase):
    def test_openrouter(self):
        self.assertEqual(
            statuses(
                "openrouter", OPENROUTER, "vendor/live", "~vendor/live-latest", "vendor/soon", "vendor/later",
                "vendor/today", "vendor/gone", "vendor/odd", "vendor/renamed",
            ),
            {
                "vendor/live": "ok",
                "~vendor/live-latest": "ok",
                "vendor/soon": "shutting down",
                "vendor/later": "ok",
                "vendor/today": "retired",
                "vendor/gone": "missing",
                "vendor/odd": "unverified",
                "vendor/renamed": "unverified",
            },
        )

    def test_openai(self):
        self.assertEqual(
            statuses(
                "openai", OPENAI, "gpt-live", "gpt-soon", "gpt-soon-2024-07-18", "gpt-later", "gpt-old",
                "gpt-estimate",
            ),
            {
                "gpt-live": "ok",
                "gpt-soon": "shutting down",
                "gpt-soon-2024-07-18": "shutting down",
                "gpt-later": "ok",
                "gpt-old": "retired",
                "gpt-estimate": "unverified",
            },
        )

    def test_anthropic(self):
        self.assertEqual(
            statuses(
                "anthropic", ANTHROPIC, "claude-live-5", "claude-overdue-4", "claude-unscheduled",
                "claude-soon-4-5", "claude-later-4", "claude-old-4-5", "claude-old-4-5-20250929", "claude-old-4",
                "claude-moved-3", "claude-odd-state", "claude-odd-date",
            ),
            {
                "claude-live-5": "ok",
                "claude-overdue-4": "ok",
                "claude-unscheduled": "ok",
                "claude-soon-4-5": "shutting down",
                "claude-later-4": "ok",
                "claude-old-4-5": "retired",
                "claude-old-4-5-20250929": "retired",
                "claude-old-4": "missing",
                "claude-moved-3": "ok",
                "claude-odd-state": "unverified",
                "claude-odd-date": "unverified",
            },
        )

    def test_gemini(self):
        self.assertEqual(
            statuses(
                "gemini", GEMINI, "gemini-live", "gemini-routed", "gemini-linked", "gemini-later", "gemini-old",
                "gemini-soon", "gemini-gone", "gemini-flash-latest",
            ),
            {
                "gemini-live": "ok",
                "gemini-routed": "ok",
                "gemini-linked": "ok",
                "gemini-later": "ok",
                "gemini-old": "retired",
                "gemini-soon": "shutting down",
                "gemini-gone": "missing",
                "gemini-flash-latest": "ok",
            },
        )

    def test_format_changes_are_unverified(self):
        cases = {
            "openrouter html": ("openrouter", "<html></html>"),
            "openrouter shape": ("openrouter", '{"data": ["vendor/live"]}'),
            "openrouter short": ("openrouter", '{"data": [{"id": "vendor/live", "expiration_date": null}]}'),
            "openai html": ("openai", "<html>200 OK</html>"),
            "openai renamed column": ("openai", OPENAI.replace("Shutdown date", "Off date")),
            "openai upcoming table gone": ("openai", OPENAI.split("## Past", 1)[1]),
            "openai past table gone": ("openai", OPENAI.split("## Past", 1)[0]),
            "openai date style": ("openai", re.sub(r"\*\*(\w+) (\d+), (\d+)\*\*", r"\2. \1 \3", OPENAI)),
            "anthropic html": ("anthropic", "<html></html>"),
            "anthropic renamed column": ("anthropic", ANTHROPIC.replace("Current state", "Lifecycle")),
            "anthropic renamed state": ("anthropic", ANTHROPIC.replace("Active", "Available")),
            "gemini html": ("gemini", "<html></html>"),
            "gemini renamed column": ("gemini", GEMINI.replace("Shutdown date", "End date")),
            "gemini reworded": ("gemini", GEMINI.replace("No shutdown date announced", "-").replace("N/A", "-")
                                .replace("May 7, 2027", "-")),
        }
        for name, (provider, text) in cases.items():
            with self.subTest(name):
                self.assertNotEqual(text, PAGES[provider])
                self.assertEqual(statuses(provider, text, "any-latest"), {"any-latest": "unverified"})

    def test_openai_ids_in_unreadable_cells_are_not_a_pass(self):
        soon = "`gpt-soon`, `gpt-soon-2024-07-18`"
        old = "`gpt-old`, `gpt-old-2025-08-07`"
        unreadable = {
            "plain text": lambda cell: cell.replace("`", ""),
            "code tags": lambda cell: re.sub(r"`([^`]+)`", r"<code>\1</code>", cell),
            "line breaks": lambda cell: cell.replace("`", "").replace(", ", "<br>"),
            "code tags and line breaks": lambda cell: re.sub(r"`([^`]+)`", r"<code>\1</code>", cell).replace(", ", "<br>"),
            "footnote": lambda cell: cell.replace("`", "").replace(",", "<sup>1</sup>"),
            "one id left plain": lambda cell: cell.replace("`", "", 2),
            "sentence": lambda cell: "Models " + cell.replace("`", "") + ".",
        }
        for name, change in unreadable.items():
            with self.subTest(name):
                self.assertEqual(
                    statuses("openai", OPENAI.replace(old, change(old)), "gpt-old", "gpt-live"),
                    {"gpt-old": "unverified", "gpt-live": "ok"},
                )
                self.assertEqual(statuses("openai", OPENAI.replace(soon, change(soon)), "gpt-soon"),
                                 {"gpt-soon": "unverified"})
        renamed = OPENAI.replace(soon, "The soon model family")
        self.assertEqual(statuses("openai", renamed, "gpt-live"), {"gpt-live": "unverified"})
        both = OPENAI.replace(old, "gpt-soon and others")
        self.assertEqual(statuses("openai", both, "gpt-soon"), {"gpt-soon": "shutting down"})
        both = OPENAI.replace(old, "gpt-later and others")
        self.assertEqual(statuses("openai", both, "gpt-later"), {"gpt-later": "unverified"})
        everywhere = OPENAI.replace("`", "")
        self.assertEqual(statuses("openai", everywhere, "gpt-old"), {"gpt-old": "unverified"})

    def test_openai_similar_ids_are_not_confused(self):
        text = OPENAI.replace("`gpt-old`, `gpt-old-2025-08-07`", "gpt-old-mini, gpt-old.1, my-gpt-old")
        self.assertEqual(statuses("openai", text, "gpt-old"), {"gpt-old": "ok"})

    def test_unexpected_parser_crash_is_unverified(self):
        with mock.patch.dict(check_models.CHECKS, {"openai": mock.Mock(side_effect=RuntimeError)}):
            self.assertEqual(statuses("openai", OPENAI, "gpt-live"), {"gpt-live": "unverified"})


class Response(io.BytesIO):
    def __init__(self, body=b"", length=0, url="https://example.test/"):
        super().__init__(body)
        self.length = length
        self.url = url

    def geturl(self):
        return self.url


def http_error(code):
    return urllib.error.HTTPError("https://example.test/", code, "::error::x", {}, io.BytesIO())


class FetchTest(unittest.TestCase):
    def fetch(self, *outcomes):
        with mock.patch.object(check_models.urllib.request, "urlopen", side_effect=outcomes) as urlopen, \
                mock.patch.object(check_models.time, "sleep"):
            try:
                return check_models.fetch("https://example.test/"), urlopen
            except check_models.FetchError as error:
                return error, urlopen

    def test_transient_errors_are_retried(self):
        truncated = Response(b"par", length=5)
        for failure in (http_error(503), http_error(429), urllib.error.URLError("reset"), TimeoutError(),
                        http.client.RemoteDisconnected(), truncated):
            with self.subTest(failure=repr(failure)):
                result, urlopen = self.fetch(failure, Response(b"page"))
                self.assertEqual(result, "page")
                self.assertEqual(urlopen.call_count, 2)
                self.assertEqual(urlopen.call_args.kwargs["timeout"], check_models.SOCKET_TIMEOUT)

    def test_retries_are_bounded(self):
        result, urlopen = self.fetch(*[http_error(503) for _ in range(5)])
        self.assertEqual(str(result), "HTTP 503 after 3 attempts")
        self.assertEqual(urlopen.call_count, 3)

    def test_permanent_error_is_not_retried(self):
        result, urlopen = self.fetch(http_error(404))
        self.assertEqual(str(result), "HTTP 404")
        self.assertEqual(urlopen.call_count, 1)

    def test_insecure_redirect_and_oversized_body_are_rejected(self):
        result, _ = self.fetch(Response(b"page", url="http://example.test/"))
        self.assertIsInstance(result, check_models.FetchError)
        with mock.patch.object(check_models, "MAX_BYTES", 3):
            result, _ = self.fetch(Response(b"page"))
        self.assertIsInstance(result, check_models.FetchError)

    def test_slow_body_is_abandoned(self):
        with mock.patch.object(check_models, "SOURCE_DEADLINE", -1):
            result, _ = self.fetch(Response(b"page"))
        self.assertIsInstance(result, check_models.FetchError)


class RunTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "src").mkdir()
        self.write(DEFAULTS, MENUS)

    def write(self, defaults, menus):
        (self.root / "src/fixit-common.sh").write_text(defaults)
        (self.root / "install.sh").write_text(menus)

    def run_check(self, **overrides):
        pages = {check_models.SOURCES[name]: text for name, text in {**PAGES, **overrides}.items()}

        def fetcher(url):
            if isinstance(pages[url], Exception):
                raise pages[url]
            return pages[url]

        summary = self.root / "summary.md"
        summary.write_text("")
        output = io.StringIO()
        with mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)}), \
                contextlib.redirect_stdout(output):
            code = check_models.main(["--root", str(self.root)], today=TODAY, fetcher=fetcher)
        return code, output.getvalue(), summary.read_text()

    def test_collects_defaults_and_menus_without_running_the_files(self):
        self.assertEqual(check_models.collect_models(self.root), {
            "openrouter": {"vendor/live": ["default", "menu"], "~vendor/live-latest": ["menu"]},
            "openai": {"gpt-live": ["default", "menu"], "gpt-other": ["menu"]},
            "anthropic": {"claude-live-5": ["default", "menu"]},
            "gemini": {"gemini-flash-latest": ["default", "menu"], "gemini-live": ["menu"]},
        })

    def test_shipped_sources_follow_the_contract(self):
        shipped = check_models.collect_models(ROOT)
        self.assertEqual(set(shipped), set(check_models.PROVIDERS))
        for provider, models in shipped.items():
            with self.subTest(provider=provider):
                self.assertIn(["default", "menu"], list(models.values()))

    def test_broken_contract_is_unverified(self):
        cases = {
            "missing default function": (DEFAULTS.replace("_fx_default_model", "_fx_other"), MENUS),
            "missing menu function": (DEFAULTS, MENUS.replace("suggested_models", "other_models")),
            "provider without output": (DEFAULTS.replace("gemini)", "other)"), MENUS),
            "two defaults": (DEFAULTS.replace("'gpt-live'", "'gpt-live' 'gpt-other'"), MENUS),
            "not an id": (DEFAULTS, MENUS.replace("gpt-other", "Pick a model")),
            "blank line": (DEFAULTS, MENUS.replace("gpt-other", "")),
            "unset variable": (DEFAULTS.replace("'gpt-live'", '"$MODEL"'), MENUS),
        }
        for name, contract in cases.items():
            with self.subTest(name):
                self.write(*contract)
                code, output, summary = self.run_check()
                self.assertEqual(code, check_models.EXIT_UNVERIFIED)
                self.assertIn("Could not collect", output)
                self.assertIn("Could not collect", summary)

    def test_healthy_run(self):
        code, output, summary = self.run_check()
        self.assertEqual(code, check_models.EXIT_OK)
        self.assertRegex(output, r"(?m)^ok +openai +gpt-live \(default, menu\): ")
        self.assertIn("| openai | gpt-live | default, menu | ok | not listed as deprecated |", summary)

    def test_retired_missing_and_expiring_models_fail(self):
        for model in ("claude-old-4-5", "claude-gone", "claude-soon-4-5"):
            with self.subTest(model):
                self.write(DEFAULTS.replace("claude-live-5", model), MENUS)
                code, output, _ = self.run_check()
                self.assertEqual(code, check_models.EXIT_RETIRED)
                self.assertIn(model, output)

    def test_unverified_source_is_not_a_pass(self):
        for failure in (check_models.FetchError("HTTP 503 after 3 attempts"), "<html></html>"):
            with self.subTest(failure=str(failure)):
                code, output, summary = self.run_check(gemini=failure)
                self.assertEqual(code, check_models.EXIT_UNVERIFIED)
                self.assertRegex(output, r"(?m)^could not verify +gemini +gemini-live ")
                self.assertRegex(output, r"(?m)^ok +openai +gpt-live ")
                self.assertIn("| could not verify |", summary)

    def test_retirement_outranks_an_unverified_source(self):
        self.write(DEFAULTS.replace("claude-live-5", "claude-old-4-5"), MENUS)
        code, output, _ = self.run_check(gemini=check_models.FetchError("HTTP 503"))
        self.assertEqual(code, check_models.EXIT_RETIRED)
        self.assertIn("could not verify", output)

    def test_fetched_text_cannot_inject_output(self):
        hostile = '<img src=x>\\n::error::pwn ##[error] | `$(id)` [x](https://evil.test)'
        page = json.loads(OPENROUTER)
        page["data"][0]["expiration_date"] = hostile
        code, output, summary = self.run_check(openrouter=json.dumps(page))
        self.assertEqual(code, check_models.EXIT_UNVERIFIED)
        for text in (output, summary):
            self.assertIn("unrecognized shutdown date", text)
            for token in ("<img", "::", "##[", "$(", "https:", "evil.test"):
                self.assertNotIn(token, text)
        row = next(line for line in summary.splitlines() if "| vendor/live |" in line)
        self.assertEqual(row.count("|"), 6)


class PackagingTest(unittest.TestCase):
    def test_workflow_runs_only_on_schedule_or_demand(self):
        text = (ROOT / ".github/workflows/model-check.yml").read_text()
        triggers = text.split("\non:\n", 1)[1].split("\n\n", 1)[0]
        self.assertEqual(re.findall(r"(?m)^  (\w+):", triggers), ["schedule", "workflow_dispatch"])
        self.assertIn("\npermissions:\n  contents: read\n\n", text)
        self.assertIn("    timeout-minutes: ", text)
        ci = (ROOT / ".github/workflows/ci.yml").read_text()
        for action in re.findall(r"uses: (\S+)", text):
            self.assertIn(action, ci)

    def test_scripts_are_not_shipped_to_npm(self):
        files = json.loads((ROOT / "package.json").read_text())["files"]
        self.assertFalse([entry for entry in files if entry.startswith(("scripts", "*", ".", "/"))])


if __name__ == "__main__":
    unittest.main()
