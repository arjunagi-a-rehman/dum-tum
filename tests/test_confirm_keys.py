import shlex
import subprocess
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

    def test_other_keys_and_pasted_text_do_nothing(self):
        for name, session, ask in self.prompts():
            for text in (" ", "q", "\t", "\x1a", "\x1b[A", "\x1bOB", "\x1b[1;5C", "y\r", "yes please\r",
                         "say yes\r", "\x1b[200~y\r\x1b[201~"):
                with self.subTest(shell=name, text=text):
                    ask()
                    session.send(text)
                    time.sleep(0.8)
                    self.assertFalse(self.marker.exists())
                    session.send("y")
                    output = session.read_until_idle("FOLDER_LIST\r\n")
                    self.assertNotIn("cancelled", output)
                    self.assertTrue(self.marker.exists(), output)

    def test_typing_a_command_at_the_prompt_does_not_answer_it(self):
        for name, session, ask in self.prompts():
            with self.subTest(shell=name):
                ask()
                for key in "say yes\r":
                    session.send(key)
                    time.sleep(0.12)
                time.sleep(0.6)
                self.assertFalse(self.marker.exists())
                session.send("\x03")
                session.read_until("cancelled\r\n")

    def test_cancel_works_right_after_an_ignored_key(self):
        for name, session, ask in self.prompts():
            for key in ("\x03", "\x04"):
                with self.subTest(shell=name, key=key):
                    ask()
                    session.send(" ")
                    time.sleep(0.2)
                    session.send(key)
                    session.read_until("cancelled\r\n")
                    session.read_until_idle(PROMPT, idle=0.3)
                    self.assertFalse(self.marker.exists())

    def test_shell_loaded_before_an_update_still_has_to_confirm(self):
        helper = shlex.quote(str(ROOT / "src" / "fixit-ai.py"))
        for name, session, ask in self.prompts():
            session.command(f"old() {{ key=\"$(printf 'OLD PROMPT ' | python3 {helper} tty-choice)\"; "
                            "printf 'RC=%s KEY=[%s]\\n' \"$?\" \"$key\"; }")
            for key, result in (("n", "RC=1 KEY=[]"), ("\x03", "RC=1 KEY=[]"),
                                ("y", "RC=0 KEY=[y]"), ("\r", "RC=0 KEY=[]")):
                with self.subTest(shell=name, key=key):
                    session.send("old\r")
                    session.read_until("OLD PROMPT ")
                    time.sleep(0.1)
                    session.send(key)
                    self.assertIn(result, session.read_until("]\r\n"))
                    session.read_until_idle(PROMPT, idle=0.15)

    def test_unknown_helper_mode_fails(self):
        result = subprocess.run(["python3", str(ROOT / "src" / "fixit-ai.py"), "not-a-mode"],
                                input="→ rm -rf build\n", capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout), (2, ""))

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
