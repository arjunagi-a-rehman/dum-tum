import io
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "src" / "fixit-ai.py"
COMMON = ROOT / "src" / "fixit-common.sh"
SHELLS = [path for name in ("bash", "zsh") if (path := shutil.which(name))]
if Path("/bin/bash").exists() and "/bin/bash" not in SHELLS:
    SHELLS.append("/bin/bash")

SPEC = spec_from_file_location("fixit_ai_model_test", HELPER)
AI_MODULE = module_from_spec(SPEC)
SPEC.loader.exec_module(AI_MODULE)

OLD = "gemini-3.8-flash-low"
OLD_CLAUDE = "claude-sonnet-4-5"
DASH = "\u2014"
AGY_NOTICE = (f"? {OLD} is no longer available {DASH} using the Antigravity default. "
              "Remove FX_MODEL from your shell config to stop trying it.\n")
CLAUDE_NOTICE = (f"? {OLD_CLAUDE} is no longer available {DASH} using the Claude Code default. "
                 "Remove FX_MODEL from your shell config to stop trying it.\n")
QUOTA = "Individual quota reached. Please upgrade your subscription to increase your limits."


def agy_unknown(model=OLD, effort=""):
    return (f'invalid model selection (--model "{model}" --effort "{effort}"): model {model} is not '
            "recognized as a known model or custom model in settings\nAvailable models:\n"
            "  Gemini Neon (High)\n  Gemini Neon (Low)")


def agy_no_effort(model=OLD, effort="low"):
    return (f'invalid model selection (--model "{model}" --effort "{effort}"): '
            f'--effort is not supported for model "{model}"')


def agy_result(error, status="ERROR", response=""):
    return json.dumps({"event": "result",
                       "result": {"status": status, "response": response, "error": error}}) + "\n"


def claude_error(text, status=404, kind="not_found_error"):
    return json.dumps({"type": "result", "subtype": "success", "is_error": True,
                       "api_error_status": status, "api_error_type": kind, "result": text})


CLAUDE_UNKNOWN = (f"There's an issue with the selected model ({OLD_CLAUDE}). "
                  "It may not exist or you may not have access to it.")
OPENCODE_UNKNOWN = json.dumps({"type": "error", "sessionID": "s", "error": {
    "type": "provider.no-route", "message": "Model unavailable: opencode/nonexistent-model"}})

UNAVAILABLE = [
    ("antigravity", agy_result(agy_unknown())),
    ("antigravity", agy_result(agy_unknown(effort="low"))),
    ("claude", claude_error(CLAUDE_UNKNOWN)),
    ("opencode", OPENCODE_UNKNOWN),
    ("opencode", json.dumps({"type": "error", "error": {
        "name": "ProviderModelNotFoundError", "data": {"modelID": "x"}}})),
    ("anthropic", json.dumps({"type": "error", "error": {
        "type": "not_found_error", "message": f"model: {OLD_CLAUDE}"}})),
    ("chat", json.dumps({"error": {"code": "model_not_found", "message": "The model does not exist"}})),
    ("chat", json.dumps({"error": {"code": 400, "message": "vendor/old is not a valid model ID"}})),
    ("chat", json.dumps({"error": {"code": 404, "message": "No endpoints found for vendor/old."}})),
    ("gemini", json.dumps({"error": {"code": 404, "status": "NOT_FOUND",
                                     "message": "models/old is not found for API version v1beta"}})),
]
OTHER = [
    ("antigravity", agy_result(QUOTA)),
    ("antigravity", agy_result(agy_no_effort())),
    ("antigravity", agy_result(
        f'invalid model selection (--model "{OLD}" --effort "bogus"): invalid --effort "bogus" (valid: low)')),
    ("antigravity", agy_result(
        'invalid model selection (--model "x\\"): model x is not recognized as a known model" '
        '--effort "bogus"): invalid --effort "bogus"')),
    ("antigravity", agy_result(None, "SUCCESS", agy_unknown())),
    ("antigravity", agy_result(None, "CANCELLED", agy_unknown())),
    ("claude", claude_error(CLAUDE_UNKNOWN, 429, "rate_limit_error")),
    ("claude", claude_error("Invalid API key", 401, "authentication_error")),
    ("claude", claude_error("Not found")),
    ("claude", json.dumps({"type": "result", "subtype": "success", "result": CLAUDE_UNKNOWN})),
    ("claude", json.dumps({"type": "result", "subtype": "success", "is_error": False,
                           "result": CLAUDE_UNKNOWN})),
    ("opencode", json.dumps({"type": "error", "error": {"type": "provider.auth", "message": "no key"}})),
    ("opencode", json.dumps({"type": "text", "part": {"type": "text", "text": OPENCODE_UNKNOWN}})),
    ("anthropic", json.dumps({"type": "error", "error": {
        "type": "not_found_error", "message": "Not found"}})),
    ("anthropic", json.dumps({"content": [{"type": "text", "text": f"model: {OLD_CLAUDE}"}]})),
    ("chat", json.dumps({"error": {"code": "insufficient_quota", "message": "quota"}})),
    ("chat", json.dumps({"error": {"code": 404, "message":
                                   "No endpoints found matching your data policy"}})),
    ("chat", json.dumps({"choices": [{"message": {"content": "x is not a valid model ID"}}]})),
    ("gemini", json.dumps({"error": {"status": "RESOURCE_EXHAUSTED", "message": "model quota"}})),
    ("gemini", json.dumps({"error": {"status": "NOT_FOUND", "message": "no such project"}})),
    ("antigravity", ""), ("claude", "not json"), ("chat", "[]"), ("opencode", "null\n3\n"),
    ("antigravity", '{"event":"result","result":null}'), ("chat", '{"error":"text"}'),
]

FAKE = r'''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys
import time

name = Path(sys.argv[0]).name
args = sys.argv[1:]
root = Path(os.environ["FX_TEST_ROOT"])
control = root / "control"


def value(option):
    return args[args.index(option) + 1] if option in args else ""


def log(kind, **extra):
    with open(root / kind, "a") as handle:
        handle.write(json.dumps({"pid": os.getpid(), "args": args, **extra}) + "\n")


def finish(line, code):
    print(line, flush=True)
    raise SystemExit(code)


if name == "claude":
    prompt = sys.stdin.read()
    log("launches", prompt=prompt)
    model = value("--model")
    if (control / "claude-quota").exists():
        finish(json.dumps({"type": "result", "subtype": "success", "is_error": True,
                           "api_error_status": 429, "api_error_type": "rate_limit_error",
                           "result": "quota reached"}), 1)
    if model and model.startswith("claude-sonnet-4"):
        print("first attempt noise", file=sys.stderr)
        finish(json.dumps({"type": "result", "subtype": "success", "is_error": True,
                           "api_error_status": 404, "api_error_type": "not_found_error",
                           "result": "There's an issue with the selected model (" + model
                                     + "). It may not exist or you may not have access to it."}), 1)
    if (control / "claude-slow-default").exists():
        time.sleep(30)
    if (control / "claude-default-fails").exists():
        finish(json.dumps({"type": "result", "subtype": "success", "is_error": True,
                           "api_error_status": 529, "result": "Overloaded"}), 1)
    finish(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                       "result": "ls -la"}), 0)

if name == "opencode":
    log("launches")
    message = "Model unavailable: " + (value("-m") or "opencode/stored")
    kind = "provider.no-route"
    if (control / "opencode-auth").exists():
        message, kind = "bad key", "provider.auth"
    finish(json.dumps({"type": "error", "error": {"type": kind, "message": message}}), 1)

log("launches")
model, effort = value("--model"), value("--effort")
selection = 'invalid model selection (--model "%s" --effort "%s"): ' % (model, effort)
known = model in ("", "good-model", "no-effort-model")


def reject(error, code=1):
    result = {"event": "result", "result": {"status": "ERROR", "response": "", "error": error}}
    print(error, file=sys.stderr, flush=True)
    finish(json.dumps(result), code)


if (control / "agy-quota").exists():
    reject("Individual quota reached.", 3)
if effort == "bogus":
    reject(selection + 'invalid --effort "bogus" (valid: none, low)')
if effort and (not known or model == "no-effort-model"
               or (not model and (control / "default-no-effort").exists())):
    reject(selection + '--effort is not supported for model "%s"' % model)
if not known or (not model and (control / "default-gone").exists()):
    reject(selection + "model %s is not recognized as a known model or custom model in settings\n"
           "Available models:\n  Gemini Neon (High)" % (model or "stored-model"))
if (control / "default-quota").exists():
    reject("Individual quota reached.", 3)
for index, line in enumerate(sys.stdin):
    (control / "turn-started").write_text(str(os.getpid()))
    if (control / "slow").exists():
        time.sleep(30)
    log("turns")
    print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "ls -la"}}), flush=True)
'''


class DetectionTests(unittest.TestCase):
    def test_only_structured_model_errors_match(self):
        for provider, raw in UNAVAILABLE:
            with self.subTest(provider=provider, raw=raw):
                self.assertTrue(AI_MODULE.model_unavailable(raw, provider))
        for provider, raw in OTHER:
            with self.subTest(provider=provider, raw=raw):
                self.assertFalse(AI_MODULE.model_unavailable(raw, provider))

    def test_antigravity_rejection_kinds(self):
        self.assertEqual(AI_MODULE.antigravity_rejection(agy_result(agy_unknown())), "model")
        self.assertEqual(AI_MODULE.antigravity_rejection(agy_result(agy_no_effort())), "effort")
        self.assertIsNone(AI_MODULE.antigravity_rejection(agy_result(QUOTA)))

    def test_notices_stay_on_one_safe_line(self):
        payloads = sys.modules["fixit_ai.payloads"]
        for provider in ("antigravity", "claude"):
            notice = payloads.fallback_notice(provider, "bad\x1b[31m\nmodel\r\tname")
            self.assertEqual(notice.count("\n"), 1)
            self.assertNotIn("\x1b", notice)
            self.assertNotIn("\r", notice)
            self.assertIn("bad\\x1b[31m model", notice)

    def test_antigravity_retries_get_only_the_remaining_time(self):
        module = sys.modules["fixit_ai.antigravity"]
        provider = {"process": None, "command": None, "rejected": set(), "effortless": set()}
        replies = [agy_no_effort(), agy_unknown()]
        timeouts = []

        def turn(state, body, timeout, *_):
            timeouts.append(timeout)
            time.sleep(0.2)
            stdout = agy_result(replies.pop(0)) if replies else "done"
            return {"status": 0, "stdout": stdout, "stderr": "dump"}

        command = ["agy", "--sandbox", "--model", OLD, "--effort", "low"]
        with mock.patch.object(module, "_antigravity_turn", turn):
            response = module._antigravity_response(provider, command, "", 5, "", 1)
            self.assertEqual(response["stdout"], "done")
            self.assertEqual(provider["command"], ["agy", "--sandbox", "--effort", "low"])
            self.assertEqual(timeouts[0], 5)
            self.assertLessEqual(timeouts[1], 4.81)
            self.assertLessEqual(timeouts[2], 4.61)
            provider.update(command=None, rejected=set(), effortless=set())
            replies.append(agy_unknown())
            timeouts.clear()
            expired = module._antigravity_response(provider, command[:4], "", 0.1, "", 1)
            self.assertEqual(expired["status"], 124)
            self.assertEqual(len(timeouts), 1)

    def test_claude_retry_gets_only_the_remaining_time(self):
        module = sys.modules["fixit_ai.supervisor"]
        calls = []

        def run(seconds, command, data):
            calls.append((seconds, command, data))
            time.sleep(0.2)
            return 1, claude_error(CLAUDE_UNKNOWN).encode(), b""

        stdin = mock.Mock(buffer=io.BytesIO(b"prompt"))
        stdin.isatty.return_value = False
        with mock.patch.object(module, "_run_captured", run), \
                mock.patch.object(module.sys, "stdin", stdin), \
                mock.patch.object(module, "_write_process_output"):
            module.run_with_model_fallback("claude", 5, ["claude", "-p", "--model", OLD_CLAUDE])
        self.assertEqual([call[1:] for call in calls], [
            (["claude", "-p", "--model", OLD_CLAUDE], b"prompt"), (["claude", "-p"], b"prompt")])
        self.assertLessEqual(calls[1][0], 4.81)

    def test_claude_interrupted_retry_prints_no_notice(self):
        module = sys.modules["fixit_ai.supervisor"]
        results = [(1, claude_error(CLAUDE_UNKNOWN).encode(), b""), (130, b"", b"")]
        stdin = mock.Mock(buffer=io.BytesIO(b"prompt"))
        stdin.isatty.return_value = False
        with mock.patch.object(module, "_run_captured", side_effect=results), \
                mock.patch.object(module.sys, "stdin", stdin), \
                mock.patch.object(module, "_write_process_output") as write:
            status = module.run_with_model_fallback("claude", 5, ["claude", "--model", OLD_CLAUDE])
        self.assertEqual(status, 130)
        write.assert_called_once_with(b"", b"")

    def run_mode(self, mode, provider, raw, **extra):
        env = {**os.environ, "FX_MODEL": "", "FX_REQUEST_MODEL": "", **extra}
        return subprocess.run([sys.executable, str(HELPER), mode, provider], input=raw, env=env,
                              text=True, capture_output=True, timeout=10, check=False)

    def test_extract_and_provider_error_print_one_fix(self):
        for provider, raw in UNAVAILABLE:
            for mode, status in (("extract", 127), ("provider-error", 0)):
                with self.subTest(provider=provider, mode=mode, raw=raw):
                    pinned = self.run_mode(mode, provider, raw, FX_MODEL="old\x1bmodel")
                    self.assertEqual((pinned.returncode, pinned.stdout), (status, ""))
                    self.assertEqual(
                        pinned.stderr,
                        f"? old\\x1bmodel is unavailable (retired, or no access) {DASH} set FX_MODEL to a current model, "
                        "or unset it to use the default.\n")
                    default = self.run_mode(mode, provider, raw, FX_REQUEST_MODEL="shipped-default")
                    self.assertEqual(default.stderr.count("\n"), 1)
                    if provider in ("chat", "anthropic", "gemini"):
                        self.assertIn("? shipped-default is unavailable (retired, or no access)", default.stderr)
                        self.assertIn("update dum-tum", default.stderr)
                    else:
                        self.assertNotIn("update dum-tum", default.stderr)
                        self.assertIn("set FX_MODEL to a current model", default.stderr)

    def test_provider_error_never_prints_answers(self):
        quota = self.run_mode("provider-error", "claude", claude_error("quota reached", 429, "rate_limit_error"))
        self.assertEqual((quota.stdout, quota.stderr), ("", "AI error: quota reached\n"))
        for provider, raw in (
            ("claude", '{"type":"result","subtype":"success","result":"rm -rf x"}'),
            ("opencode", '{"type":"text","part":{"type":"text","text":"rm -rf x"}}'),
            ("chat", '{"choices":[{"message":{"content":"rm -rf x"}}]}'),
            ("claude", "garbage"), ("opencode", ""),
        ):
            with self.subTest(provider=provider, raw=raw):
                result = self.run_mode("provider-error", provider, raw)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))


class FakeProviderCase(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory(dir="/tmp")
        self.tmpdir = Path(self.tempdir.name)
        self.control = self.tmpdir / "control"
        self.control.mkdir()
        bindir = self.tmpdir / "bin"
        bindir.mkdir()
        for name in ("agy", "claude", "opencode"):
            (bindir / name).write_text(FAKE)
            (bindir / name).chmod(0o755)
        self.agy = bindir / "agy"
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("FX_")}
        self.env.update({"FX_TEST_ROOT": str(self.tmpdir), "TMPDIR": str(self.tmpdir),
                         "PATH": f"{bindir}{os.pathsep}{self.env['PATH']}"})
        self.sessions = []

    def tearDown(self):
        for session in self.sessions:
            subprocess.run([sys.executable, str(HELPER), "antigravity-stop", str(session)],
                           capture_output=True, timeout=8, check=False)
        self.tempdir.cleanup()

    def session(self):
        path = Path(tempfile.mkdtemp(prefix="fixit-agy.", dir=self.tmpdir))
        self.sessions.append(path)
        return path

    def records(self, kind="launches"):
        path = self.tmpdir / kind
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def clear(self):
        for kind in ("launches", "turns"):
            (self.tmpdir / kind).unlink(missing_ok=True)

    def shell(self, shell, body, provider, **env):
        script = (f"set -u; source {shlex.quote(str(COMMON))}; FX_PROVIDER={provider}; "
                  "_FX_ANTIGRAVITY_CONFINEMENT_SUPPORTED=1; _FX_CLAUDE_CONFINEMENT_SUPPORTED=1; "
                  "_fx_opencode_confinement_supported() { return 0; }; "
                  "_fx_confirm_ai_send() { printf 'approved\\n'; }; "
                  "_fx_confirm_run() { printf 'suggest:%s\\n' \"$1\"; }; " + body)
        return subprocess.run([shell, "-c", script], cwd=self.tmpdir, env={**self.env, **env},
                              text=True, capture_output=True, timeout=40, check=False)


class AntigravityRecoveryTests(FakeProviderCase):
    BASE = ["--sandbox", "--mode", "plan", "--disable-slash-commands"]

    def command(self, session, *options, timeout="20", owner=None):
        return [sys.executable, str(HELPER), "antigravity-request", str(session),
                str(owner or os.getpid()), timeout, str(self.agy), *self.BASE, *options]

    def request(self, session, *options, timeout="20", content="x"):
        return subprocess.run(self.command(session, *options, timeout=timeout),
                              input=json.dumps({"event": "user", "message": {"content": content}}), text=True,
                              capture_output=True, env=self.env, timeout=30, check=False)

    def options(self):
        launches = self.records()
        for launch in launches:
            self.assertEqual(launch["args"][:4], self.BASE)
        return [launch["args"][4:] for launch in launches]

    def test_retired_model_recovers_once_and_keeps_the_provider(self):
        session = self.session()
        first = self.request(session, "--model", OLD)
        second = self.request(session, "--model", OLD)
        unset = self.request(session)
        self.assertEqual([r.returncode for r in (first, second, unset)], [0, 0, 0])
        self.assertIn("ls -la", first.stdout)
        self.assertNotIn("not recognized", first.stdout)
        self.assertEqual(first.stderr, AGY_NOTICE)
        self.assertEqual(second.stderr, "")
        self.assertEqual(self.options(), [["--model", OLD], []])
        self.assertEqual(len({turn["pid"] for turn in self.records("turns")}), 1)

    def test_rejection_before_reading_a_large_prompt_still_recovers(self):
        result = self.request(self.session(), "--model", OLD, content="x" * 300000)
        self.assertEqual((result.returncode, result.stderr), (0, AGY_NOTICE))
        self.assertIn("ls -la", result.stdout)

    def test_different_model_is_tried_afresh(self):
        session = self.session()
        self.request(session, "--model", OLD)
        good = self.request(session, "--model", "good-model")
        self.assertEqual((good.returncode, good.stderr), (0, ""))
        other = self.request(session, "--model", "other-old")
        self.assertIn("? other-old is no longer available", other.stderr)
        again = self.request(session, "--model", OLD)
        self.assertEqual((again.returncode, again.stderr), (0, ""))
        self.assertEqual(self.options(), [["--model", OLD], [], ["--model", "good-model"],
                                          ["--model", "other-old"], []])

    def test_retired_model_with_effort_keeps_the_effort(self):
        session = self.session()
        first = self.request(session, "--model", OLD, "--effort", "low")
        second = self.request(session, "--model", OLD, "--effort", "low")
        self.assertEqual((first.returncode, first.stderr), (0, AGY_NOTICE))
        self.assertEqual((second.returncode, second.stderr), (0, ""))
        self.assertEqual(self.options(), [["--model", OLD, "--effort", "low"], ["--model", OLD],
                                          ["--effort", "low"]])

    def test_current_model_without_effort_support_is_kept(self):
        session = self.session()
        first = self.request(session, "--model", "no-effort-model", "--effort", "low")
        second = self.request(session, "--model", "no-effort-model", "--effort", "low")
        self.assertIn("ls -la", first.stdout)
        self.assertEqual(first.stderr, "? no-effort-model does not support reasoning effort low "
                                       f"{DASH} continuing without it.\n")
        self.assertEqual(second.stderr, "")
        self.assertEqual(self.options(), [["--model", "no-effort-model", "--effort", "low"],
                                          ["--model", "no-effort-model"]])

    def test_at_most_two_retries_per_request(self):
        session = self.session()
        (self.control / "default-no-effort").touch()
        first = self.request(session, "--model", OLD, "--effort", "low")
        self.assertIn("--effort is not supported", first.stdout)
        self.assertEqual(first.stderr, AGY_NOTICE)
        self.assertEqual(len(self.records()), 3)
        second = self.request(session, "--model", OLD, "--effort", "low")
        self.assertIn("ls -la", second.stdout)
        self.assertEqual(second.stderr.count("\n"), 1)
        self.assertIn("The Antigravity default model does not support", second.stderr)
        self.assertEqual(self.options()[3:], [[]])

    def test_other_errors_never_retry(self):
        for marker, options, text in (
            ("agy-quota", ("--model", OLD, "--effort", "low"), "quota"),
            ("unused", ("--model", "good-model", "--effort", "bogus"), "invalid --effort"),
            ("unused", ("--model", OLD, "--effort", "bogus"), "invalid --effort"),
            ("default-gone", (), "not recognized"),
            ("default-gone", ("--effort", "low"), "not recognized"),
        ):
            with self.subTest(options=options, marker=marker):
                (self.control / marker).touch()
                result = self.request(self.session(), *options)
                self.assertIn(text, result.stdout)
                self.assertNotIn("no longer available", result.stderr)
                self.assertNotIn("Available models", result.stderr)
                self.assertEqual(len(self.records()), 1)
                (self.control / marker).unlink()
                self.clear()

    def test_failing_default_is_reported_and_rejection_is_remembered(self):
        session = self.session()
        (self.control / "default-quota").touch()
        failed = self.request(session, "--model", OLD)
        self.assertIn("quota", failed.stdout)
        self.assertTrue(failed.stderr.startswith(AGY_NOTICE))
        (self.control / "default-quota").unlink()
        time.sleep(0.3)
        recovered = self.request(session, "--model", OLD)
        self.assertEqual((recovered.returncode, recovered.stderr), (0, ""))
        self.assertEqual(self.options(), [["--model", OLD], [], []])

    def test_retries_share_the_request_deadline(self):
        session = self.session()
        (self.control / "slow").touch()
        started = time.monotonic()
        result = self.request(session, "--model", OLD, timeout="3")
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("Available models", result.stderr)

    def start_slow_fallback(self, session, owner=None):
        (self.control / "slow").touch()
        process = subprocess.Popen(self.command(session, "--model", OLD, owner=owner),
                                   stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, env=self.env, text=True)
        process.stdin.write('{"event":"user","message":{"content":"x"}}')
        process.stdin.close()
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        marker = self.control / "turn-started"
        self.wait_until(marker.exists)
        return process, int(marker.read_text() or self.records()[-1]["pid"])

    def wait_until(self, condition):
        deadline = time.monotonic() + 8
        while not condition() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(condition())

    @staticmethod
    def gone(pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        return False

    def test_client_disconnect_during_fallback_stops_it(self):
        session = self.session()
        process, provider = self.start_slow_fallback(session)
        process.kill()
        self.wait_until(lambda: self.gone(provider))
        (self.control / "slow").unlink()
        recovered = self.request(session, "--model", OLD)
        self.assertEqual((recovered.returncode, recovered.stderr), (0, AGY_NOTICE))

    def test_owner_death_during_fallback_stops_the_worker(self):
        session = self.session()
        owner = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            _, provider = self.start_slow_fallback(session, owner.pid)
        finally:
            owner.send_signal(signal.SIGKILL)
            owner.wait()
        self.wait_until(lambda: self.gone(provider) and not session.exists())

    def test_command_substitution_requests_share_the_recovery(self):
        for shell in SHELLS:
            for effort in ("", "low"):
                with self.subTest(shell=shell, effort=effort):
                    result = self.shell(
                        shell, "( _fx_ai_resolve list files ); ( _fx_ai_resolve list files ); "
                        "_fx_antigravity_stop", "antigravity", FX_MODEL=OLD, FX_VARIANT=effort)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.count("approved"), 2)
                    self.assertEqual(result.stdout.count("suggest:ls -la"), 2)
                    self.assertEqual(result.stderr.count("no longer available"), 1)
                    self.assertNotIn("Available models", result.stderr)
                    self.assertNotIn("gave no answer", result.stderr)
                    self.assertEqual(len(self.records()), 3 if effort else 2)
                    self.assertEqual(len({turn["pid"] for turn in self.records("turns")}), 1)
                    self.clear()

    def test_missing_cli_default_prints_one_fix(self):
        (self.control / "default-gone").touch()
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.shell(shell, "_fx_ai_resolve list files; rc=$?; _fx_antigravity_stop; exit $rc",
                                    "antigravity", FX_MODEL=OLD)
                self.assertEqual(result.returncode, 127)
                self.assertEqual(result.stderr.count("is unavailable"), 1, result.stderr)
                self.assertNotIn("using the Antigravity default", result.stderr)
                self.assertNotIn("Available models", result.stderr)
                self.assertNotIn("gave no answer", result.stderr)


class OneShotRecoveryTests(FakeProviderCase):
    def test_claude_retries_once_with_identical_confinement(self):
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.shell(shell, "_fx_ai_resolve list files", "claude",
                                    FX_MODEL=OLD_CLAUDE, FX_VARIANT="low")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "approved\nsuggest:ls -la\n")
                self.assertEqual(result.stderr, "\033[36m…asking claude\033[0m\n" + CLAUDE_NOTICE)
                first, second = self.records()
                index = first["args"].index("--model")
                self.assertEqual(first["args"][:index] + first["args"][index + 2:], second["args"])
                for flag in ("--tools", "--safe-mode", "--strict-mcp-config", "--effort"):
                    self.assertIn(flag, second["args"])
                self.assertEqual(first["prompt"], second["prompt"])
                self.assertIn("list files", second["prompt"])
                self.clear()

    def test_claude_without_model_works_under_nounset(self):
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.shell(shell, "_fx_ai_claude list files", "claude")
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "ls -la\n", ""))
                self.assertEqual(len(self.records()), 1)
                self.clear()

    def test_claude_other_errors_are_reported_without_retry(self):
        (self.control / "claude-quota").touch()
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.shell(shell, "_fx_ai_claude list files", "claude", FX_MODEL=OLD_CLAUDE)
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (1, "", "AI error: quota reached\n"))
                self.assertEqual(len(self.records()), 1)
                self.clear()

    def test_claude_default_failure_keeps_status(self):
        (self.control / "claude-default-fails").touch()
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.shell(shell, "_fx_ai_claude list files", "claude", FX_MODEL=OLD_CLAUDE)
                self.assertEqual((result.returncode, result.stdout), (1, ""))
                self.assertEqual(result.stderr, CLAUDE_NOTICE + "AI error: Overloaded\n")
                self.assertEqual(len(self.records()), 2)
                self.clear()

    def test_claude_retry_shares_the_timeout(self):
        (self.control / "claude-slow-default").touch()
        started = time.monotonic()
        result = self.shell(SHELLS[0], "_fx_ai_claude list files", "claude",
                            FX_MODEL=OLD_CLAUDE, FX_AI_TIMEOUT="3")
        self.assertEqual((result.returncode, result.stdout), (124, ""))
        self.assertLess(time.monotonic() - started, 20)

    def test_opencode_never_switches_models(self):
        for shell in SHELLS:
            for model in ("opencode/old", ""):
                with self.subTest(shell=shell, model=model):
                    result = self.shell(shell, "_fx_ai_resolve list files", "opencode", FX_MODEL=model)
                    self.assertEqual((result.returncode, result.stdout), (1, "approved\n"))
                    lines = result.stderr.splitlines()
                    self.assertEqual(len(lines), 2, result.stderr)
                    self.assertIn(f"{model or 'The default OpenCode model'} is unavailable (retired, or no access)", lines[1])
                    self.assertEqual(len(self.records()), 1)
                    self.clear()

    def test_opencode_other_errors_are_reported(self):
        (self.control / "opencode-auth").touch()
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.shell(shell, "_fx_ai_opencode list files", "opencode", FX_MODEL="m")
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (1, "", "AI error: bad key\n"))

    def test_http_prints_one_fix_and_never_retries(self):
        cases = (
            ("openrouter", "OPENROUTER_API_KEY", UNAVAILABLE[7][1]),
            ("openai", "OPENAI_API_KEY", UNAVAILABLE[6][1]),
            ("anthropic", "ANTHROPIC_API_KEY", UNAVAILABLE[5][1]),
            ("gemini", "GEMINI_API_KEY", UNAVAILABLE[9][1]),
        )
        for shell in SHELLS:
            for provider, key, payload in cases:
                for model in ("pinned-old", ""):
                    with self.subTest(shell=shell, provider=provider, model=model):
                        result = self.shell(
                            shell, f"_fx_ai_http() {{ printf 'call\\n' >>calls; printf '%s' {shlex.quote(payload)}; }}; "
                            "_fx_ai_resolve list files", provider, FX_MODEL=model, **{key: "test-key"})
                        self.assertEqual((result.returncode, result.stdout), (127, "approved\n"))
                        lines = result.stderr.splitlines()
                        self.assertEqual(len(lines), 2, result.stderr)
                        if model:
                            self.assertIn("? pinned-old is unavailable (retired, or no access)", lines[1])
                            self.assertIn("unset it", lines[1])
                        else:
                            self.assertNotIn("The default model", lines[1])
                            self.assertIn("update dum-tum", lines[1])
                        calls = self.tmpdir / "calls"
                        self.assertEqual(calls.read_text(), "call\n")
                        calls.unlink()

    def test_http_other_errors_keep_existing_output(self):
        payload = '{"error":{"code":"insufficient_quota","message":"quota"}}'
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.shell(shell, f"_fx_ai_http() {{ printf '%s' {shlex.quote(payload)}; }}; "
                                    "_fx_ai_resolve list files", "openai", OPENAI_API_KEY="test-key")
                self.assertEqual(result.returncode, 127)
                self.assertIn("AI error: quota\n", result.stderr)
                self.assertIn("AI gave no answer", result.stderr)


if __name__ == "__main__":
    unittest.main()
