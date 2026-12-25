import shlex
import tempfile
import time
import unittest
from pathlib import Path

from tests.test_send_approval import SHELLS
from tests.test_shell_interactive import PROMPT, ROOT, ShellSession


ASK = "[Enter] run  [e] edit  [n] cancel"


@unittest.skipUnless(SHELLS, "zsh or Bash 4+ is required")
class ConfirmKeyTest(unittest.TestCase):
    def prompts(self, line="zzshow me all folders"):
        for name, argv in SHELLS.items():
            with tempfile.TemporaryDirectory() as tmp:
                self.marker = Path(tmp) / "ran"
                session = ShellSession(argv, tmp)
                try:
                    session.command(f"source {shlex.quote(str(ROOT / 'src' / f'fixit.{name}'))}; FX_PROVIDER=openai; "
                                    "unset FX_AI_CONFIRM; _fx_ai_ready() { return 0; }; "
                                    "_fx_ai() { echo 'echo FOLDER_LIST; touch ran'; }")

                    def ask():
                        self.marker.unlink(missing_ok=True)
                        session.send(line + "\r")
                        session.read_until(ASK)
                        time.sleep(0.1)
                    yield name, session, ask
                finally:
                    session.close()

    def test_enter_and_y_run_the_command_and_show_its_output(self):
        for name, session, ask in self.prompts():
            for key in ("\r", "\n", "y", "Y"):
                with self.subTest(shell=name, key=key):
                    ask()
                    session.send(key)
                    output = session.read_until_idle("FOLDER_LIST\r\n")
                    self.assertTrue(self.marker.exists(), output)
                    self.assertNotIn("cancelled", output)

    def test_cancel_keys_say_so_and_leave_it_on_screen(self):
        for name, session, ask in self.prompts():
            for key in ("n", "N", "\x03", "\x04", "\x1b"):
                with self.subTest(shell=name, key=key):
                    ask()
                    session.send(key)
                    output = session.read_until("cancelled\r\n")
                    after = session.read_until_idle(PROMPT, idle=0.3)
                    self.assertNotIn("\x1b[A", after)
                    self.assertNotIn("Traceback", output + after)
                    self.assertFalse(self.marker.exists())
            self.assertIn("STILL_WORKS", session.command("printf STILL_WORKS"))

    def test_other_keys_do_nothing(self):
        for name, session, ask in self.prompts():
            with self.subTest(shell=name):
                ask()
                session.send(" q7\t\x1b[A\x1bOB\x1b[1;5C\x1a")
                time.sleep(0.5)
                self.assertFalse(self.marker.exists())
                session.send("y")
                output = session.read_until_idle("FOLDER_LIST\r\n")
                self.assertNotIn("cancelled", output)
                self.assertTrue(self.marker.exists(), output)

    def test_unknown_command_prompt_uses_the_same_keys(self):
        for name, session, ask in self.prompts("zzqqfolders --all"):
            with self.subTest(shell=name):
                ask()
                session.send("\x03")
                session.read_until("cancelled\r\n")
                session.read_until_idle(PROMPT, idle=0.3)
                self.assertFalse(self.marker.exists())
                ask()
                session.send("y")
                session.read_until_idle("FOLDER_LIST\r\n")
                self.assertTrue(self.marker.exists())


if __name__ == "__main__":
    unittest.main()
