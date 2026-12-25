import os
import pty
import re
import select
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "install.sh"
COMMON = ROOT / "src" / "fixit-common.sh"
SHELLS = [path for name in ("bash", "zsh") if (path := shutil.which(name))]
KEY_VARS = {
    "openrouter": "OPENROUTER_API_KEY",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
}
OLD_DEFAULTS = {
    "openrouter": "deepseek/deepseek-v4-flash",
    "openai": "gpt-4o-mini",
    "anthropic": "claude-sonnet-4-5",
    "gemini": "gemini-2.5-flash",
}
CLI_PROVIDERS = {"opencode": "opencode", "claude": "claude", "codex": "codex", "antigravity": "agy"}
AGY_LISTING = (
    "Fetching available models...\n"
    "gemini-4-neon-high\tGemini Neon (High)\n"
    "gemini-4-neon-low\tGemini Neon (Low)\n"
)
CLI_STUB = r"""#!/bin/sh
name=${0##*/}
printf '%s %s\n' "$name" "$*" >> "$STUB_DIR/calls"
case "$name $1" in
  'agy models'|'opencode models')
    [ ! -f "$STUB_DIR/models.sleep" ] || exec sleep 60
    [ ! -f "$STUB_DIR/models.out" ] || cat "$STUB_DIR/models.out"
    [ ! -f "$STUB_DIR/models.fail" ] || exit 1
    ;;
  'agy --help')
    printf '%s\n' '  --sandbox' '  --mode <MODE>  choices: plan' '  --disable-slash-commands' \
      '  --input-format <FORMAT>' '  --output-format <FORMAT>'
    ;;
  agy*)
    while IFS= read -r line; do
      printf '%s\n' '{"event":"result","result":{"status":"SUCCESS","response":"ls -la\n"}}'
    done
    ;;
  'opencode run')
    if [ "$2" = --help ]; then
      printf '%s\n' '  --pure  disable plugins' '  --format <FORMAT>  choices: json'
    else
      printf '%s\n' '{"type":"text","part":{"type":"text","text":"ls -la"}}'
    fi
    ;;
  'opencode debug')
    printf '%s\n' '{"permission":{"*":"deny"},"tools":{"*":false},"plugin":[]}'
    ;;
esac
"""


def shell_function(path, name):
    match = re.search(rf"^{name}\(\) \{{\n.*?^\}}$", path.read_text(), re.M | re.S)
    if match is None:
        raise AssertionError(f"{name} not found in {path}")
    return match.group(0)


class ModelSelectionTest(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.base = Path(self.tempdir.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.rc = self.home / ".zshrc"
        self.stubs = self.base / "stubs"
        self.stubs.mkdir()
        for name in CLI_PROVIDERS.values():
            stub = self.stubs / name
            stub.write_text(CLI_STUB)
            stub.chmod(0o755)
        curl = self.stubs / "curl"
        curl.write_text("#!/bin/sh\ncat >/dev/null\nexit 1\n")
        curl.chmod(0o755)

    def env(self, provider=None, **values):
        env = {name: value for name, value in os.environ.items()
               if not name.startswith("FX_") and not name.endswith("_API_KEY") and name != "ZDOTDIR"}
        env.update({
            "HOME": str(self.home),
            "FIXIT_HOME": str(self.base / "install"),
            "PATH": f"{self.stubs}:/usr/bin:/bin",
            "SHELL": "/bin/zsh",
            "STUB_DIR": str(self.stubs),
        })
        if provider in KEY_VARS:
            env[KEY_VARS[provider]] = "test-key"
        env.update(values)
        return env

    def save(self, provider, model=None, variant=None, rc=None):
        lines = ["# >>> fixit.zsh >>>", f"export FX_PROVIDER={shlex.quote(provider)}"]
        if model is not None:
            lines.append(f"export FX_MODEL={shlex.quote(model)}")
        if variant is not None:
            lines.append(f"export FX_VARIANT={shlex.quote(variant)}")
        (rc or self.rc).write_text("\n".join([*lines, "# <<< fixit.zsh <<<", ""]))

    def command(self, *args, skip_test=True, shell="zsh"):
        return ["/bin/bash", str(INSTALLER), "--skip-deps", "--shell", shell,
                *(["--skip-ai-test"] if skip_test else []), *args]

    def install(self, *args, env, skip_test=True, shell="zsh"):
        result = subprocess.run(
            self.command("--yes", *args, skip_test=skip_test, shell=shell),
            cwd=ROOT, env=env, text=True, capture_output=True, timeout=60, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def install_interactive(self, *args, env, answers=(), skip_test=True):
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(ROOT)
            command = self.command(*args, skip_test=skip_test)
            os.execve(command[0], command, env)
        prompt = re.compile(rb"Paste key now[^\n]*: |Select \[1-\d+\] \(default \d+\): |Model id[^\n\[]*\[[^\n]*\]: ")
        pending = list(answers)
        output = bytearray()
        answered = 0
        status = None
        deadline = time.monotonic() + 60
        try:
            while time.monotonic() < deadline:
                ready, _, _ = select.select([fd], [], [], 0.1)
                if ready:
                    try:
                        output.extend(os.read(fd, 4096))
                    except OSError:
                        pass
                    found = prompt.search(output, answered)
                    if found:
                        answered = found.end()
                        answer = b""
                        if not found.group().startswith(b"Paste") and pending:
                            answer = pending.pop(0).encode()
                        time.sleep(0.1)
                        os.write(fd, answer + b"\r")
                waited, status = os.waitpid(pid, os.WNOHANG)
                if waited == pid:
                    break
            else:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
                self.fail(output.decode(errors="replace"))
        finally:
            os.close(fd)
        text = output.decode(errors="replace").replace("\r\n", "\n")
        self.assertEqual(os.waitstatus_to_exitcode(status), 0, text)
        return text

    def saved_model(self, rc=None):
        exports = [line for line in (rc or self.rc).read_text().splitlines()
                   if line.startswith("export FX_MODEL=")]
        self.assertLessEqual(len(exports), 1)
        return shlex.split(exports[0])[1].partition("=")[2] if exports else None

    def calls(self):
        log = self.stubs / "calls"
        return log.read_text().splitlines() if log.exists() else []

    def listing(self, text):
        (self.stubs / "models.out").write_text(text)

    def default_model(self, provider, shell="/bin/bash"):
        script = shell_function(COMMON, "_fx_default_model") + '\n_fx_default_model "$1"'
        return subprocess.run([shell, "-c", script, "test", provider], text=True,
                              capture_output=True, check=True).stdout.strip()

    def suggested(self, provider):
        script = "set -eu\n" + shell_function(INSTALLER, "suggested_models") + '\nsuggested_models "$1"'
        return subprocess.run(["/bin/bash", "-c", script, "test", provider], text=True,
                              capture_output=True, check=True).stdout.splitlines()

    def test_contract_functions_stand_alone_and_agree(self):
        for shell in SHELLS:
            for provider in KEY_VARS:
                with self.subTest(shell=shell, provider=provider):
                    self.assertEqual(self.default_model(provider, shell), self.suggested(provider)[0])
            for provider in ("opencode", "claude", "codex", "antigravity", "none", ""):
                with self.subTest(shell=shell, provider=provider):
                    self.assertEqual(self.default_model(provider, shell), "")
                    self.assertEqual(self.suggested(provider), [])

    def test_http_requests_use_default_only_without_fx_model(self):
        script = """
source "$1"
_fx_ai_sys_prompt() { printf system; }
_fx_ai_user_payload() { printf '{}'; }
_fx_transport_extract() { printf '%s\\n%s\\n' "$3" "$4"; }
"_fx_ai_$2" test
"""
        for shell in SHELLS:
            for provider in KEY_VARS:
                for chosen in ("", "chosen-model"):
                    with self.subTest(shell=shell, provider=provider, chosen=chosen):
                        env = self.env(provider, FX_MODEL=chosen)
                        result = subprocess.run([shell, "-c", script, "test", str(COMMON), provider],
                                                env=env, text=True, capture_output=True, timeout=20, check=True)
                        expected = chosen or self.default_model(provider)
                        if provider == "gemini":
                            self.assertIn(f"/models/{expected}:generateContent", result.stdout)
                        else:
                            self.assertIn(f'"model": "{expected}"', result.stdout)

    def test_noninteractive_install_leaves_model_unset(self):
        for provider in (*KEY_VARS, *CLI_PROVIDERS):
            with self.subTest(provider=provider):
                self.rc.unlink(missing_ok=True)
                output = self.install("--provider", provider, env=self.env(provider))
                self.assertIn(f"export FX_PROVIDER='{provider}'", self.rc.read_text())
                self.assertIsNone(self.saved_model())
                self.assertNotIn("()", output)
                self.assertNotIn("unset FX_MODEL", output)

    def test_shipped_default_saved_by_old_installer_is_dropped(self):
        cases = [(provider, True) for provider in OLD_DEFAULTS] + [("openai", False)]
        for provider, exported in cases:
            with self.subTest(provider=provider, exported=exported):
                model = OLD_DEFAULTS[provider]
                self.save(provider, model)
                env = self.env(provider)
                if exported:
                    env.update(FX_PROVIDER=provider, FX_MODEL=model)
                output = self.install(env=env)
                self.assertIsNone(self.saved_model())
                self.assertIn(f"Removing saved FX_MODEL={model}", output)
                self.assertNotIn("Keeping existing FX_MODEL", output)
                self.assertEqual("unset FX_MODEL" in output, exported)

    def test_chosen_saved_model_is_kept(self):
        for exported in (False, True):
            with self.subTest(exported=exported):
                self.save("openai", "gpt-4o")
                env = self.env("openai")
                if exported:
                    env.update(FX_PROVIDER="openai", FX_MODEL="gpt-4o")
                output = self.install(env=env)
                self.assertEqual(self.saved_model(), "gpt-4o")
                self.assertIn(f"Keeping existing FX_MODEL from {self.rc}", output)

    def test_explicit_model_is_never_dropped(self):
        self.save("openai", "gpt-4o-mini")
        self.install("--model", "gpt-4o-mini",
                     env=self.env("openai", FX_PROVIDER="openai", FX_MODEL="gpt-4o-mini"))
        self.assertEqual(self.saved_model(), "gpt-4o-mini")

        self.listing(AGY_LISTING)
        self.save("antigravity", "gemini-3.8-flash-low")
        self.install("--model", "gemini-3.8-flash-low", env=self.env(), skip_test=False)
        self.assertEqual(self.saved_model(), "gemini-3.8-flash-low")
        self.assertNotIn("agy models", self.calls())

    def test_reinstall_from_same_shell_does_not_restore_removed_model(self):
        self.listing(AGY_LISTING)
        cases = (("openai", "gpt-4o-mini", ()), ("antigravity", "gemini-3.8-flash-low", ()),
                 ("opencode", "opencode/big-pickle", ("--provider", "claude")))
        for provider, model, args in cases:
            with self.subTest(provider=provider):
                self.save(provider, model)
                env = self.env(provider, FX_PROVIDER=provider, FX_MODEL=model)
                for attempt in range(3):
                    output = self.install(*args, env=env, skip_test=bool(args))
                    self.assertIsNone(self.saved_model(), attempt)
                self.assertIn(f"Ignoring FX_MODEL={model} from this shell", output)
                self.assertEqual(self.rc.read_text().count("# removed by the installer: "), 1)

    def test_removed_model_stays_removed_after_choosing_another(self):
        self.save("openai", "gpt-4o-mini")
        stale = self.env("openai", FX_PROVIDER="openai", FX_MODEL="gpt-4o-mini")
        self.install(env=stale)
        self.install("--model", "gpt-6.1-terra", env=self.env("openai"))
        self.assertEqual(self.saved_model(), "gpt-6.1-terra")
        self.install(env=stale)
        self.assertNotEqual(self.saved_model(), "gpt-4o-mini")
        self.install("--model", "gpt-4o-mini", env=stale)
        self.assertEqual(self.saved_model(), "gpt-4o-mini")
        self.assertNotIn("# removed by the installer: ", self.rc.read_text())

    def test_chosen_old_default_survives_plain_reinstall(self):
        self.install("--provider", "openai", "--model", "gpt-4o-mini", env=self.env("openai"))
        for values in ({}, {"FX_PROVIDER": "openai", "FX_MODEL": "gpt-4o-mini"}):
            self.install(env=self.env("openai", **values))
            self.assertEqual(self.saved_model(), "gpt-4o-mini")

    def test_antigravity_display_name_is_kept(self):
        self.listing("Fetching available models...\ngemini-4-neon-low\tGemini Neon (Low)\n")
        self.save("antigravity", "Gemini Neon (Low)")
        self.install(env=self.env(), skip_test=False)
        self.assertEqual(self.saved_model(), "Gemini Neon (Low)")

    def test_env_model_differing_from_saved_is_explicit(self):
        self.save("openai", "gpt-4o")
        self.install(env=self.env("openai", FX_PROVIDER="openai", FX_MODEL="gpt-4o-mini"))
        self.assertEqual(self.saved_model(), "gpt-4o-mini")

    def test_env_model_is_matched_against_either_rc_file(self):
        self.save("openai", "gpt-4o-mini")
        bashrc = self.home / ".bashrc"
        self.install(shell="bash", env=self.env("openai", FX_PROVIDER="openai", FX_MODEL="gpt-4o-mini"))
        self.assertIsNone(self.saved_model(bashrc))

    def test_model_chosen_in_one_rc_file_survives_a_stale_default_in_the_other(self):
        bashrc = self.home / ".bashrc"
        for chosen_rc, stale_rc, shell in ((bashrc, self.rc, "bash"), (self.rc, bashrc, "zsh")):
            with self.subTest(shell=shell):
                bashrc.unlink(missing_ok=True)
                self.rc.unlink(missing_ok=True)
                self.save("openai", "gpt-4o-mini", rc=stale_rc)
                self.install("--provider", "openai", "--model", "gpt-4o-mini", shell=shell, env=self.env("openai"))
                output = self.install(shell=shell, env=self.env("openai"))
                self.assertEqual(self.saved_model(chosen_rc), "gpt-4o-mini")
                self.assertIn(f"Keeping existing FX_MODEL from {chosen_rc}", output)

    def test_saved_model_is_not_carried_to_another_provider(self):
        self.save("antigravity", "gemini-3.8-flash-low")
        output = self.install("--provider", "openai", env=self.env(
            "openai", FX_PROVIDER="antigravity", FX_MODEL="gemini-3.8-flash-low"))
        self.assertIsNone(self.saved_model())
        self.assertIn("saved for antigravity, not openai", output)

    def test_unlisted_antigravity_model_is_dropped_and_variant_kept(self):
        self.listing(AGY_LISTING)
        for exported in (False, True):
            with self.subTest(exported=exported):
                self.save("antigravity", "gemini-3.8-flash-low", "low")
                env = self.env()
                if exported:
                    env.update(FX_PROVIDER="antigravity", FX_MODEL="gemini-3.8-flash-low", FX_VARIANT="low")
                output = self.install(env=env, skip_test=False)
                self.assertIsNone(self.saved_model())
                self.assertIn("'agy models' no longer lists it", output)
                self.assertIn("export FX_VARIANT='low'", self.rc.read_text())
                requests = [call for call in self.calls() if "stream-json" in call]
                self.assertNotIn("--model", requests[-1])
                self.assertIn("--effort low", requests[-1])

    def test_listed_antigravity_model_is_kept(self):
        self.listing(AGY_LISTING)
        self.save("antigravity", "gemini-4-neon-low")
        self.install(env=self.env(), skip_test=False)
        self.assertEqual(self.saved_model(), "gemini-4-neon-low")
        self.assertEqual(self.calls().count("agy models"), 1)

    def test_antigravity_model_survives_unusable_listing(self):
        cases = {
            "failed": (AGY_LISTING, "models.fail"),
            "timed-out": ("", "models.sleep"),
            "empty": ("", None),
            "banner-only": ("Fetching available models...\n", None),
        }
        for name, (listing, flag) in cases.items():
            with self.subTest(case=name):
                self.listing(listing)
                if flag:
                    (self.stubs / flag).touch()
                self.save("antigravity", "gemini-3.8-flash-low")
                limit = {"FX_AI_READY_TIMEOUT": "5"} if name == "timed-out" else {}
                self.install(env=self.env(**limit), skip_test=False)
                self.assertEqual(self.saved_model(), "gemini-3.8-flash-low")
                self.assertIn("agy models", self.calls())
                if flag:
                    (self.stubs / flag).unlink()

    def test_unlisted_opencode_model_is_kept_with_warning(self):
        self.listing("opencode/big-pickle\nopenai/gpt-6-luna\n")
        self.save("opencode", "anthropic/claude-sonnet-4")
        output = self.install(env=self.env(), skip_test=False)
        self.assertEqual(self.saved_model(), "anthropic/claude-sonnet-4")
        self.assertIn("not listed by 'opencode models'; keeping it", output)

        self.save("opencode", "openai/gpt-6-luna")
        output = self.install(env=self.env(), skip_test=False)
        self.assertEqual(self.saved_model(), "openai/gpt-6-luna")
        self.assertNotIn("not listed by", output)

    def test_skip_ai_test_reconciles_without_running_a_cli(self):
        self.listing(AGY_LISTING)
        for provider in ("antigravity", "opencode"):
            with self.subTest(provider=provider):
                self.save(provider, "vendor/retired-model")
                self.install(env=self.env())
                self.assertEqual(self.saved_model(), "vendor/retired-model")
                self.assertEqual(self.calls(), [])

    def test_failed_install_leaves_dropped_model_in_rc(self):
        self.listing(AGY_LISTING)
        self.save("antigravity", "gemini-3.8-flash-low")
        before = self.rc.read_bytes()
        stub = self.stubs / "agy"
        stub.write_text(CLI_STUB.replace('"status":"SUCCESS"', '"status":"ERROR"'))
        result = subprocess.run(self.command("--yes", skip_test=False), cwd=ROOT, env=self.env(),
                                text=True, capture_output=True, timeout=60, check=False)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Removing saved FX_MODEL", result.stdout)
        self.assertEqual(self.rc.read_bytes(), before)

    def test_menu_default_leaves_model_unset(self):
        labels = dict.fromkeys(KEY_VARS, "dum-tum default")
        labels.update(opencode="OpenCode default", claude="Claude Code default",
                      codex="Codex CLI default", antigravity="Antigravity CLI default")
        for provider, label in labels.items():
            with self.subTest(provider=provider):
                self.rc.unlink(missing_ok=True)
                output = self.install_interactive("--provider", provider, env=self.env(provider))
                self.assertIn(f"[1] ({label} — recommended)", output)
                self.assertIn(f"Model: ({label})", output)
                self.assertIsNone(self.saved_model())
                for index, model in enumerate(self.suggested(provider), 2):
                    self.assertIn(f"[{index}] {model}\n", output)

    def test_provider_menu_offers_antigravity_and_keeps_it_as_the_current_choice(self):
        for current, expected in (("antigravity", "antigravity"), ("claude", "claude"), (None, "opencode")):
            with self.subTest(current=current):
                self.rc.unlink(missing_ok=True)
                values = {"FX_PROVIDER": current} if current else {}
                output = self.install_interactive(env=self.env(**values))
                self.assertIn("[7] Antigravity CLI (uses your local agy auth; no verified tool block)\n", output)
                self.assertIn("[8] Skip AI", output)
                self.assertIn(f"Provider: {expected}\n", output)
                self.assertIn(f"export FX_PROVIDER='{expected}'\n", self.rc.read_text())
                self.assertEqual("does not have a verified no-tools boundary" in output, expected == "antigravity")

    def test_provider_menu_keeps_antigravity_saved_in_the_shell_config(self):
        self.save("antigravity")
        output = self.install_interactive(env=self.env())
        self.assertIn("Provider: antigravity\n", output)

    def test_provider_menu_can_select_antigravity(self):
        output = self.install_interactive(env=self.env(), answers=("7",))
        self.assertIn("Provider: antigravity\n", output)
        self.assertIn("does not have a verified no-tools boundary", output)

    def test_provider_menu_never_defaults_to_antigravity_on_its_own(self):
        for name in ("opencode", "claude", "codex"):
            (self.stubs / name).unlink()
        output = self.install_interactive(env=self.env("openrouter"))
        self.assertIn("[5] Antigravity CLI", output)
        self.assertIn("Provider: openrouter\n", output)

    def test_provider_menu_explains_a_current_provider_it_cannot_offer(self):
        output = self.install_interactive(env=self.env(FX_PROVIDER="codex"))
        self.assertIn("but it is not supported", output)
        self.assertNotIn("Detected Codex", output)
        self.assertNotIn("] Codex", output)
        self.assertIn("Your current provider, codex, is not supported", output)
        (self.stubs / "agy").unlink()
        self.rc.unlink()
        output = self.install_interactive(env=self.env(FX_PROVIDER="antigravity"))
        self.assertIn("Your current provider, antigravity, was not found on PATH", output)
        self.assertNotIn("] Antigravity", output)

    def test_menu_choice_and_custom_model_are_saved(self):
        choices = self.suggested("openrouter")
        self.install_interactive("--provider", "openrouter", env=self.env("openrouter"), answers=("4",))
        self.assertEqual(self.saved_model(), choices[2])
        self.rc.unlink()
        self.install_interactive("--provider", "openrouter", env=self.env("openrouter"),
                                 answers=(str(len(choices) + 2), "vendor/custom"))
        self.assertEqual(self.saved_model(), "vendor/custom")

    def test_menu_preselects_kept_model(self):
        for model in ("claude-haiku-5-5", "my-custom-model"):
            with self.subTest(model=model):
                self.save("anthropic", model)
                self.install_interactive("--provider", "anthropic", env=self.env("anthropic"))
                self.assertEqual(self.saved_model(), model)

    def test_menu_does_not_preselect_dropped_model(self):
        self.save("gemini", "gemini-2.5-flash")
        output = self.install_interactive("--provider", "gemini", env=self.env(
            "gemini", FX_PROVIDER="gemini", FX_MODEL="gemini-2.5-flash"))
        self.assertIn("(default 1)", output)
        self.assertNotIn("current shell/env default", output)
        self.assertIsNone(self.saved_model())

        self.listing(AGY_LISTING)
        self.save("antigravity", "gemini-3.8-flash-low")
        output = self.install_interactive("--provider", "antigravity", env=self.env(), skip_test=False)
        self.assertIn("[2] gemini-4-neon-high\n", output)
        self.assertNotIn("Fetching", output)
        self.assertNotIn("current shell/env default", output)
        self.assertIsNone(self.saved_model())
        self.assertEqual(self.calls().count("agy models"), 1)


if __name__ == "__main__":
    unittest.main()
