import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_shell_interactive import PROMPT, ROOT, ShellSession


SEND = "[y] send  [n] cancel"
RUN = "[Enter] run  [e] edit  [n] cancel"
ENGLISH = "zzlist all the files"


def bash4():
    path = shutil.which("bash")
    if path is None:
        return None
    major = subprocess.check_output([path, "-c", "echo ${BASH_VERSINFO[0]}"], text=True)
    return path if int(major) >= 4 else None


SHELLS = {name: argv for name, argv in (
    ("zsh", [shutil.which("zsh"), "-f", "-i"]),
    ("bash", [bash4(), "--noprofile", "--norc", "-i"]),
) if argv[0]}


@unittest.skipUnless(SHELLS, "zsh or Bash 4+ is required")
class SendApprovalTest(unittest.TestCase):
    def sessions(self):
        for name, argv in SHELLS.items():
            with self.subTest(shell=name), tempfile.TemporaryDirectory() as tmp:
                self.base = Path(tmp)
                self.runtime = self.base / "runtime"
                shutil.copytree(ROOT / "src", self.runtime,
                                ignore=shutil.ignore_patterns("__pycache__", ".ai-approved"))
                self.work = self.base / "work"
                self.work.mkdir()
                self.record = self.runtime / ".ai-approved"
                self.calls = self.base / "calls"
                self.argv, self.adapter = argv, self.runtime / f"fixit.{name}"
                self.open_sessions = []
                try:
                    yield self.open()
                finally:
                    for session in self.open_sessions:
                        session.close()

    def open(self, provider="openai"):
        session = ShellSession(self.argv, str(self.work))
        self.open_sessions.append(session)
        session.command(f"source {shlex.quote(str(self.adapter))}; unset FX_AI_CONFIRM; FX_PROVIDER={provider}; unalias -a; _fx_ai_ready() {{ return 0; }}; "
                        f"_fx_ai() {{ echo \"$FX_PROVIDER\" >> {shlex.quote(str(self.calls))}; echo 'echo hi'; }}")
        return session

    def sent(self):
        return self.calls.read_text().split() if self.calls.exists() else []

    def ask(self, session, line=ENGLISH):
        session.send(line + "\r")
        output = session.read_until(SEND)
        self.assertNotIn("…asking", output)
        return output

    def approve(self, session, line=ENGLISH):
        output = self.ask(session, line)
        session.send("y")
        self.decline_command(session)
        return output

    def go_straight(self, session, line=ENGLISH):
        session.send(line + "\r")
        output = self.decline_command(session)
        self.assertNotIn(SEND, output)
        self.assertNotIn("untrusted_context", output)
        return output

    def decline_command(self, session):
        output = session.read_until(RUN)
        session.send("n")
        session.read_until_idle(PROMPT, idle=0.15)
        return output

    def cancel(self, session, line=ENGLISH):
        output = self.ask(session, line)
        session.send("n")
        session.read_until_idle(PROMPT, idle=0.15)
        session.send("\x15")
        return output

    def test_asks_once_per_provider_and_remembers_across_shells(self):
        for session in self.sessions():
            output = self.approve(session)
            self.assertIn("AI request to openai", output)
            self.assertIn('"task": "' + ENGLISH + '"', output)
            self.assertIn("later requests to openai go without asking", output)
            self.assertIn("FX_AI_CONFIRM=always", output)
            self.assertNotIn("$'", output)
            self.assertEqual(self.record.read_text(), "openai\n")
            self.assertEqual(self.record.stat().st_mode & 0o777, 0o600)
            output = self.go_straight(session)
            self.assertIn("…asking openai", output)
            self.assertIn("→ echo hi", output)
            self.go_straight(self.open())
            other = self.open("gemini")
            self.assertIn("AI request to gemini", self.approve(other))
            self.go_straight(other)
            self.assertEqual(self.record.read_text(), "openai\ngemini\n")
            self.assertEqual(self.sent(), ["openai"] * 3 + ["gemini"] * 2)

    def test_cancel_sends_nothing_and_is_not_remembered(self):
        for session in self.sessions():
            self.cancel(session)
            self.assertFalse(self.record.exists())
            self.cancel(session)
            self.assertEqual(self.sent(), [])

    def test_always_asks_every_time(self):
        for session in self.sessions():
            for value in ("always", "Always", "1", "''"):
                session.command(f"FX_AI_CONFIRM={value}")
                self.assertNotIn("without asking", self.approve(session))
                self.assertFalse(self.record.exists())
            session.command("FX_AI_CONFIRM=once")
            self.approve(session)
            self.go_straight(session)
            for value in ("always", "''"):
                session.command(f"FX_AI_CONFIRM={value}")
                self.cancel(session)

    def test_asks_again_when_something_was_redacted(self):
        for session in self.sessions():
            self.approve(session)
            secret = self.work / "ghp_abcdefghijklmnopqrstuvwxyz0123456789"
            secret.touch()
            output = self.cancel(session)
            self.assertIn("looked like a password or key", output)
            self.assertIn("[REDACTED", output)
            self.assertNotIn(secret.name, output)
            self.assertEqual(self.sent(), ["openai"])
            secret.unlink()
            self.go_straight(session)

    def test_asks_again_for_a_single_unknown_word(self):
        for session in self.sessions():
            self.approve(session)
            output = self.cancel(session, "Zq7xWv93kLmPqR")
            self.assertIn("could be a password typed by mistake", output)
            self.assertEqual(self.sent(), ["openai"])

    def test_fix_asks_again_for_a_single_unknown_word(self):
        for session in self.sessions():
            self.approve(session)
            for line in ("Zq7xWv93kLmPqR", "  Zq7xWv93kLmPqR  "):
                self.cancel(session, line)
                self.assertIn("could be a password typed by mistake", self.cancel(session, "fix"))
            self.assertEqual(self.sent(), ["openai"])
            session.command("false one two")
            self.assertIn("…asking openai", self.go_straight(session, "fix"))

    def test_no_terminal_means_nothing_is_sent(self):
        for session in self.sessions():
            self.approve(session)
            output = session.command("_fx_ai_resolve list all files 2>/dev/null; printf 'STATUS=%s\\n' \"$?\"")
            self.assertIn("STATUS=1", output)
            self.assertEqual(self.sent(), ["openai"])

    def test_unwritable_install_directory_keeps_asking(self):
        for session in self.sessions():
            session.command("_FX_AI_APPROVED=/nonexistent/dir/approved")
            self.assertNotIn("nonexistent", self.approve(session))
            self.approve(session)
            self.assertEqual(self.sent(), ["openai"] * 2)


if __name__ == "__main__":
    unittest.main()
