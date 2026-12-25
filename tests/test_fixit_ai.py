#!/usr/bin/env python3
"""Unit tests for src/fixit-ai.py (stdlib only — run: python3 -m unittest)."""

import importlib.util
import io
import json
import os
import re
import sys
import time
import unittest
from contextlib import redirect_stderr
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parent.parent / "src" / "fixit-ai.py"
spec = importlib.util.spec_from_file_location("fixit_ai", MODULE_PATH)
fixit_ai = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixit_ai)


class SecretReviewTest(unittest.TestCase):
    def test_qualified_names(self):
        for name in ("GITHUB_TOKEN_PROD", "OPENAI_API_KEY_BACKUP", "MY_SECRET_VALUE"):
            self.assertNotIn("sensitive-value", fixit_ai.redact_secrets(name + "=sensitive-value"))

    def test_parameterized_auth(self):
        for scheme in ("AWS4-HMAC-SHA256", "Digest"):
            value = 'curl -H "Authorization: ' + scheme + ' Credential=private, Signature=signed-secret"'
            self.assertNotIn("signed-secret", fixit_ai.redact_secrets(value))

    def test_digest_with_quoted_parameters(self):
        value = "curl -H 'Authorization: Digest username=\"user\", nonce=\"private-nonce\", response=\"signed-secret\"' https://example.com"
        redacted = fixit_ai.redact_secrets(value)
        self.assertNotIn("private-nonce", redacted)
        self.assertNotIn("signed-secret", redacted)
        self.assertIn("https://example.com", redacted)

    def test_compact_quoted_labels(self):
        self.assertEqual(fixit_ai.redact_secrets('{"token":"private-value"}'), '{"token":"[REDACTED]"}')

    def test_script_names(self):
        for value in ("npm run secret:scan", "make token:refresh"):
            self.assertEqual(value, fixit_ai.redact_secrets(value))


class TestHeadOf(unittest.TestCase):
    def test_plain_command(self):
        self.assertEqual(fixit_ai.head_of("ls -la"), "ls")

    def test_sudo_stripped(self):
        self.assertEqual(fixit_ai.head_of("sudo rm -rf /tmp/x"), "rm")

    def test_path_stripped(self):
        self.assertEqual(fixit_ai.head_of("/usr/bin/find ."), "find")

    def test_empty(self):
        self.assertEqual(fixit_ai.head_of(""), "")
        self.assertEqual(fixit_ai.head_of("   "), "")

    def test_sudo_multiple_spaces(self):
        self.assertEqual(fixit_ai.head_of("sudo    apt update"), "apt")

    def test_sudo_with_path(self):
        self.assertEqual(fixit_ai.head_of("sudo /bin/rm -f x"), "rm")

    def test_leading_whitespace_and_tabs(self):
        self.assertEqual(fixit_ai.head_of("\t  git\tstatus"), "git")

    def test_sudo_only(self):
        self.assertEqual(fixit_ai.head_of("sudo"), "sudo")

    def test_sudo_no_args(self):
        self.assertEqual(fixit_ai.head_of("sudo "), "sudo")


class TestRcExportValue(unittest.TestCase):
    def test_reads_only_inside_single_complete_managed_block(self):
        text = "\n".join(
            (
                "export FX_PROVIDER='before'",
                "# >>> fixit.zsh >>>",
                "export FX_PROVIDER='openai'",
                "# <<< fixit.zsh <<<",
                "export FX_PROVIDER='after'",
            )
        )
        self.assertEqual(fixit_ai.rc_export_value(text, "FX_PROVIDER"), "openai")

    def test_rejects_absent_unbalanced_reversed_and_duplicate_blocks(self):
        cases = (
            "export FX_PROVIDER='outside'\n",
            "# >>> fixit.zsh >>>\nexport FX_PROVIDER='openai'\n",
            "export FX_PROVIDER='openai'\n# <<< fixit.zsh <<<\n",
            "# <<< fixit.zsh <<<\nexport FX_PROVIDER='openai'\n# >>> fixit.zsh >>>\n",
            "# >>> fixit.zsh >>>\nexport FX_PROVIDER='openai'\n# >>> fixit.zsh >>>\n# <<< fixit.zsh <<<\n",
            "# >>> fixit.zsh >>>\nexport FX_PROVIDER='openai'\n# <<< fixit.zsh <<<\n# <<< fixit.zsh <<<\n",
            "# >>> fixit.zsh >>>\nexport FX_PROVIDER='openai'\n# <<< fixit.zsh <<<\n# >>> fixit.zsh >>>\nexport FX_PROVIDER='anthropic'\n# <<< fixit.zsh <<<\n",
        )
        for text in cases:
            with self.subTest(text=text):
                self.assertEqual(fixit_ai.rc_export_value(text, "FX_PROVIDER"), "")

    def test_does_not_read_export_after_end_marker(self):
        text = "\n".join(
            (
                "# >>> fixit.zsh >>>",
                "export FX_MODEL='inside'",
                "# <<< fixit.zsh <<<",
                "export OPENAI_API_KEY='after'",
            )
        )
        self.assertEqual(fixit_ai.rc_export_value(text, "OPENAI_API_KEY"), "")


class TestHelpOptions(unittest.TestCase):
    def check(self, help_text, *options):
        import io

        old_stdin = sys.stdin
        sys.stdin = io.StringIO(help_text)
        try:
            return fixit_ai.cmd_help_options(list(options))
        finally:
            sys.stdin = old_stdin

    def test_real_option_declarations_and_values_are_accepted(self):
        help_text = """Options:
  -s, --sandbox <MODE>
          Sandbox mode (possible values: read-only, workspace-write)
      --ignore-user-config
          Ignore user configuration
      --ephemeral  Run without persistence
"""
        self.assertEqual(
            self.check(
                help_text,
                "--sandbox=read-only",
                "--ignore-user-config",
                "--ephemeral",
            ),
            0,
        )

    def test_indented_description_examples_are_not_declarations(self):
        help_text = """Options:
  --legacy <TEXT>  Deprecated; old examples include:
      --sandbox read-only
      --ignore-user-config
      --ignore-rules
      --ephemeral
"""
        self.assertEqual(
            self.check(
                help_text,
                "--sandbox=read-only",
                "--ignore-user-config",
                "--ignore-rules",
                "--ephemeral",
            ),
            1,
        )

    def test_nested_option_value_does_not_apply_to_preceding_option(self):
        help_text = """Options:
  --sandbox <MODE>
    --legacy <MODE>  choices: read-only
  --ignore-user-config
  --ignore-rules
  --ephemeral
"""
        self.assertEqual(
            self.check(
                help_text,
                "--sandbox=read-only",
                "--ignore-user-config",
                "--ignore-rules",
                "--ephemeral",
            ),
            1,
        )

    def test_space_separated_option_mentions_are_not_alias_declarations(self):
        self.assertEqual(self.check("--pure --format\n", "--pure", "--format"), 1)

    def test_example_section_is_not_an_option_section(self):
        help_text = """Examples:
  --sandbox
  --mode <MODE>  plan
  --disable-slash-commands
"""
        self.assertEqual(
            self.check(
                help_text, "--sandbox", "--mode=plan", "--disable-slash-commands"
            ),
            1,
        )


class TestSecretRedaction(unittest.TestCase):
    def test_positive_matrix(self):
        cases = (
            (
                'export OPENAI_API_KEY = "alpha beta gamma"',
                'export OPENAI_API_KEY = "[REDACTED]"',
            ),
            (
                "MY_SECRET_TOKEN = 'one two three'",
                "MY_SECRET_TOKEN = '[REDACTED]'",
            ),
            ("PASSWORD=hunter2", "PASSWORD=[REDACTED]"),
            (
                'deploy --api-key "flag value with spaces" --force',
                'deploy --api-key "[REDACTED]" --force',
            ),
            (
                "deploy --apikey = 'another flag value' --force",
                "deploy --apikey = '[REDACTED]' --force",
            ),
            (
                'curl -H "Authorization: Bearer abc.def.ghi" example.com',
                'curl -H "Authorization: Bearer [REDACTED]" example.com',
            ),
            (
                'curl -H "X-API-Key: header-secret" example.com',
                'curl -H "X-API-Key: [REDACTED]" example.com',
            ),
            (
                "postgresql://alice:s3cr3t@db.local/app",
                "postgresql://alice:[REDACTED]@db.local/app",
            ),
            ('password: "open sesame"', 'password: "[REDACTED]"'),
            ('"client_secret": "json value"', '"client_secret": "[REDACTED]"'),
            (
                "token=abc123&safe=true",
                "token=[REDACTED]&safe=true",
            ),
            (
                "key sk-abcdefghijklmnop here",
                "key [REDACTED-KEY] here",
            ),
            (
                "aws AKIAIOSFODNN7EXAMPLE here",
                "aws [REDACTED-KEY] here",
            ),
            (
                "github ghp_abcdefghijklmnopqrstuvwxyz here",
                "github [REDACTED-KEY] here",
            ),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertTrue(fixit_ai.has_secrets(raw))
                self.assertEqual(fixit_ai.redact_secrets(raw), expected)
                self.assertFalse(fixit_ai.has_secrets(expected))

    def test_negative_matrix(self):
        cases = (
            "git push origin main",
            "curl --password",
            "curl -H 'Authorization: Bearer' example.com",
            "token_count=800",
            "monkey=banana",
            "passwordless=true",
            "https://example.com/path",
            "api key rotation policy",
            "sk-short",
            "AKIA is an AWS key prefix",
        )
        for raw in cases:
            with self.subTest(raw=raw):
                self.assertFalse(fixit_ai.has_secrets(raw))
                self.assertEqual(fixit_ai.redact_secrets(raw), raw)

    def test_adversarial_matrix_leaks_no_part_of_the_value(self):
        cases = (
            "API_KEY=abc'LEAK'",
            'API_KEY="abc"LEAK',
            "API_KEY=abc\\ LEAK",
            "API_KEY=$'one LEAK'",
            'TOKEN="a\\"b LEAK"',
            'API_KEY="unterminated LEAK',
            'API_KEY="first\nLEAK"',
            "alias x='API_KEY=\"cut off LEAK",
            'docker run -e "API_KEY=two LEAK" image',
            "don't print API_KEY='two LEAK'",
            "PASSWORD+=LEAK",
            "PGPASSWORD=LEAK psql",
            "MYSQL_PWD=LEAK mysql",
            "dbPassword=LEAK",
            "AccountKey=LEAK;EndpointSuffix=x",
            "deploy --auth-token LEAK",
            "deploy --access-token=LEAK",
            "deploy --github-token LEAK",
            "deploy --db-password 'two LEAK'",
            "deploy --secret-key LEAK",
            "deploy --secret-access-key LEAK",
            "deploy --passphrase LEAK",
            "deploy --private-key LEAK",
            'curl -H "Authorization: ApiKey LEAK"',
            'curl -H "Authorization: Custom one LEAK"',
            'curl -H "X-API-Key: one LEAK"',
            'curl -H "PRIVATE-TOKEN: LEAK"',
            'curl -H "Cookie: a=b; session=LEAK"',
            '{"Authorization": "Bearer LEAK"}',
            'curl -d "{\\"password\\":\\"LEAK\\"}"',
            "curl -u user:LEAK https://example.com",
            "curl --user 'user:two LEAK' https://example.com",
            "sshpass -p LEAK ssh host",
            "mysql -u root -pLEAK db",
            "redis://:LEAK@host:6379",
            "postgres://user:p/LEAK@host/db",
            "postgres://user:p@LEAK@host/db",
            "git clone https://LEAKLEAKLEAKLEAKLEAKLEAK@github.com/a/b",
            "https://example.com/?a=1&access_token=LEAK",
            "passphrase: LEAK",
            "https://aws:" + "p" * 2000 + "LEAK@d.example.com/simple/",
            "https://" + "u" * 300 + ":LEAK@host/x",
            "tool --clientsecret LEAK",
            "tool --clientsecret 'two LEAK'",
            "mysql -uroot--password LEAK db",
            "a' X-API-Key: \"x' LEAK\"",
            "a' Authorization: \"x' LEAK\"",
            "\"Authorization: 'x' LEAK\"",
            "postgres://u:LEAK-PGPASSWORD=tail@host/db",
            "postgres://u:LEAKdbPassword=x@host/db",
            "postgres://u:LEAK-cookie:x@host/db",
            "postgres://u:LEAK-TOKEN=x@host/db",
            "Cookie: a=b; session=LEAK",
            "Cookie: a=b; c=d; session=LEAK; e=LEAK",
            "Set-Cookie:session=LEAK; Path=/",
            "Cookie: session='two LEAK'; other=LEAK",
            '{"Cookie": "session=LEAK"}',
            "curl -u :LEAK https://example.com",
            "curl -su user:LEAK https://example.com",
            "curl -u 'first last:LEAK' https://example.com",
            "curl -u 'user:abc'LEAK https://example.com",
            "export \"API_KEY=\"LEAK",
            "sshpass -v -p LEAK ssh host",
            "docker exec db mysql -uroot -pLEAK",
            "Cookie: a=x|y; session=LEAK",
            "Cookie: a=x&y; session=LEAK",
            "Cookie: a=b; flag; session=LEAK",
            "curl -sSfOu user:LEAK https://example.com",
            "curl -4u user:LEAK https://example.com",
            'curl -u "$USER":LEAK https://example.com',
            "curl -u 'user':LEAK https://example.com",
            "curl -u first\\ last:LEAK https://example.com",
            "'API_KEY=abc'/LEAK",
            '"API_KEY="-LEAK',
            "tool --ask-pass --token LEAK",
            "PGPASSWORD=\npassword: LEAK",
            '"token=x"password: "LEAK"',
            "API_KEY=\nLEAK",
            "a='ls'\nAPI_KEY=\nLEAK",
            "a=PGPASSWORD=\nLEAK",
            "F=--token\nLEAK",
            "x=password:\nLEAK",
            "H=Authorization:\nLEAK",
            "curl -H 'Cookie: a=b c=LEAK; it'\\''s=1' https://example.com",
            "'password: one ''LEAK'",
            'a="app --token it\\\\\'sLEAK go"',
            'sh -c "app --password \\"two LEAK\\" go"',
            "a='sh -c \"app --password \\\"two LEAK\\\" go\"'",
            "a=$'echo x\\napp --token it\\\\\\'sLEAK'",
            "find /etc/mysql -print -exec mysql -pLEAK ;",
            "mysql -printLEAK db",
            "mysql -path'LEAK' db",
            "curl --user-agent=a:b --user me:LEAK https://example.com",
            "mysql -pv'&LEAK' db",
            'mysql -pv" LEAK" db',
            "mysql -prune')LEAK' db",
            "postgres://u:$PORT/LEAK@host/db",
            "http://user:$PORT/LEAK@host",
            "http://user:${PASS:-3000}/LEAK@host",
            'curl -u "me:[REDACTED]"/LEAK https://example.com',
            'curl -u "me:[REDACTED]"' "'-LEAK' https://example.com",
            'curl -u "me:[REDACTED]"" LEAK" https://example.com',
            "postgres://u:${PASS:-1234}/LEAK@host/db",
            "postgres://u:$PASS/LEAK@host/db",
            "postgres://u:$passport/LEAK@host/db",
        )
        for raw in cases:
            with self.subTest(raw=raw):
                redacted = fixit_ai.redact_secrets(raw)
                self.assertTrue(fixit_ai.has_secrets(raw))
                self.assertNotIn("LEAK", redacted)
                self.assertFalse(fixit_ai.has_secrets(redacted), redacted)

    def test_redaction_keeps_the_surrounding_command(self):
        cases = (
            ('curl -H "X-API-Key: a b" -d "foo" url', 'curl -H "X-API-Key: [REDACTED]" -d "foo" url'),
            ('connect(password="abc", port=1)', 'connect(password="[REDACTED]", port=1)'),
            ('{"token":"a","b":1}', '{"token":"[REDACTED]","b":1}'),
            ("Cookie: a=b; c=d next", "Cookie: [REDACTED] next"),
            ("curl -u 'me:pw' https://x", "curl -u 'me:[REDACTED]' https://x"),
            ('f("Authorization: x", "y")', 'f("Authorization: [REDACTED]", "y")'),
            ("a' X-API-Key: \"x' y\" z", "a' X-API-Key: \"[REDACTED]\" z"),
            ("curl -u me:pw https://x", "curl -u me:[REDACTED] https://x"),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(fixit_ai.redact_secrets(raw), expected)

    def test_secrets_in_neighbouring_aliases_are_all_redacted(self):
        secrets = (
            'curl -H "Authorization: Bearer {}" https://x',
            'curl -H "X-API-Key: {}" https://x',
            'curl -H "Cookie: s={}" https://x',
            'docker run -e "API_KEY={}" img',
            'docker run -e API_KEY="{}" img',
            'tool "--token={}" run',
            'tool --auth-token "{}" run',
            'curl -u "user:{}" https://x',
            'PGPASSWORD="{}" psql',
            'curl "https://u:{}@x"',
        )
        swap = str.maketrans("'\"", "\"'")
        for first in secrets + ('grep "API_KEY=" .env',):
            for second in secrets:
                for between in ("\n", "\nl='ls -la'\n"):
                    raw = f"a='{first.format('LEAK1')}'{between}b='{second.format('LEAK2')}'\nc='git status'"
                    for text in (raw, raw.translate(swap)):
                        with self.subTest(text=text):
                            redacted = fixit_ai.redact_secrets(text)
                            self.assertNotIn("LEAK", redacted)
                            self.assertEqual(redacted.count("\n"), text.count("\n"))
                            self.assertIn("git status", redacted)

    def test_single_quoted_secrets_inside_single_quoted_aliases_are_redacted(self):
        def posix(body):
            return "'" + body.replace("'", "'\\''") + "'"

        def zsh(body):
            return "".join("\\'" if part == "'" else f"'{part}'"
                           for part in re.split("(')", body) if part)

        def rc_quotes(body):
            return "'" + body.replace("'", "''") + "'"

        def ansi(body):
            return "$'" + f"cd x\n{body}".replace("'", "\\'").replace("\n", "\\n") + "'"

        def nested(body):
            return posix("sh -c " + posix(body))

        commands = (
            "mysql -p{} db",
            "mysql -u root -p{} db",
            "sshpass -p {} ssh host",
            "sshpass -p{} ssh host",
            "curl -u me:{} https://x",
            "export DB_PASS={}; run",
            "app --password {} go",
            "app --password={} go",
            "PGPASSWORD={} psql",
            "psql && PGPASSWORD={}",
        )
        for command in commands:
            for secret in ("'LEAK'", "'two LEAK'"):
                for quote in (posix, zsh, rc_quotes, ansi, nested):
                    alias = "a=" + quote(command.format(secret))
                    other = quote("git log --format='%h'")
                    for text in (alias, f"b={other}\n{alias}\nc='git status'"):
                        with self.subTest(text=text):
                            redacted = fixit_ai.redact_secrets(text)
                            self.assertNotIn("LEAK", redacted)
                            self.assertEqual(redacted.count("\n"), text.count("\n"))
                            self.assertEqual("git status" in redacted, "git status" in text)
                            self.assertFalse(fixit_ai.has_secrets(redacted), redacted)

        self.assertEqual(
            fixit_ai.redact_secrets("a='app --password '\\''two words'\\'' go'"),
            "a='app --password '\\''[REDACTED]'\\'' go'",
        )
        self.assertNotIn("LEAK", fixit_ai.redact_secrets("a='sshpass -p '\\''cut off LEAK"))

    def test_nested_secrets_in_neighbouring_aliases_do_not_expose_each_other(self):
        def posix(body):
            return "'" + body.replace("'", "'\\''") + "'"

        commands = (
            'curl -d "{{\\"user\\": \\"me\\", \\"password\\": \\"{}\\"}}" https://x',
            'ssh prod "mysql -p{} db"',
            'watch "sshpass -p {} ssh h"',
            'echo "$(mysql -p"{}" db)"',
            "ssh h \"echo 'hi there'; API_KEY='two {}'\"",
            'curl -u "me:p {}" https://x',
            "curl -u 'me:it'\\''s{}' https://x",
            "PGPASSWORD='{}' psql",
            "sh -c 'curl -H '\\''Authorization: Bearer {}'\\'' x'",
        )
        for first in commands:
            for second in commands:
                text = "\n".join((
                    "alias a=" + posix(first.format("LEAK1")),
                    "alias b=" + posix(second.format("LEAK2")),
                    "alias st='git status'",
                ))
                with self.subTest(text=text):
                    redacted = fixit_ai.redact_aliases(text)
                    self.assertNotIn("LEAK", redacted)
                    self.assertTrue(redacted.endswith("\nalias st='git status'"), redacted)
                    self.assertIn("\nalias b='", redacted)
                    self.assertFalse(fixit_ai.has_secrets(redacted), redacted)

    def test_nested_secret_does_not_hide_another_from_the_text_before_it(self):
        for raw in (
            'curl -u "$(vault read --token \\"x\\"):LEAK" https://x',
            'curl --user "me:LEAK --token \\"x\\"" https://x',
            'Cookie: "s=LEAK; token=\\"x\\""',
            'curl -u me":LEAK --token \\"x\\"" https://x',
            'curl -H Cookie:a"=LEAK; token=\\"x\\"" https://x',
            'ssh h "curl -H Cookie:\\ s=LEAK x; app --token \\"x\\""',
            'ssh h "app --token \\"x\\"; curl -u me\\:LEAK x"',
            """curl -d '{"secret":"{\\"token\\":\\"x\\",\\"pin\\":\\"LEAK\\"}"}' https://x""",
            """curl -d '{"credentials":"{\\"password\\":\\"x\\",\\"client_id\\":\\"LEAK\\"}"}' x""",
            """curl -d '{"password":"a\\"LEAK token=x"}' https://x""",
            """x="$(curl -d "{\\"password\\": \\"aa\\\\\\"LEAK\\"}" https://x)\"""",
            "curl -u 'me:aa'\\''b'\\''LEAK' https://x",
            "curl -H Cookie:\\ 'token='\\''x'\\''; s=LEAK' https://x",
            'curl -d "{\\\'password\\\': \\\'LEAK\\\', \\"token\\": \\"x\\"}" https://x',
            "tool $'{\\\"password\\\": \\\"LEAK\\\", \\'token\\': \\'x\\'}'",
        ):
            for text in (raw, "a='" + raw.replace("'", "'\\''") + "'"):
                with self.subTest(text=text):
                    self.assertNotIn("LEAK", fixit_ai.redact_secrets(text))

    def test_quote_character_in_a_secret_does_not_expose_a_later_one(self):
        for raw in (
            """curl -u "me:pa'ss" https://a; ssh h 'mysql -u root -pLEAK db'""",
            """curl -H "Authorization: Bearer x'y" -H 'Cookie: theme=dark; sid=LEAK' https://h""",
            """curl -H 'Authorization: Bearer pa"ss' -d "{\\"password\\":\\"x\\"}" -H "Cookie: a=LEAK" h""",
            """curl -H "Cookie: s=pa'ss" -u 'me:my LEAK' https://h""",
            """curl -u "me:pa'ss" https://h; ssh h 'sshpass -p LEAK ssh i'""",
            """curl -H "Cookie: s=one LEAK; token=pa'ss" https://h""",
            """curl -H "Cookie: s=x; token=it's LEAK; token=y" https://h""",
            """curl --proxy-user 'p:LEAK' -u "me:LEAK" https://h""",
        ):
            for text in (raw, "a='" + raw.replace("'", "'\\''") + "'",
                         "a='" + raw.replace("'", "''") + "'"):
                with self.subTest(text=text):
                    self.assertNotIn("LEAK", fixit_ai.redact_aliases(text))
                    self.assertNotIn("LEAK", fixit_ai.redact_secrets(text))

    def test_command_substitution_is_redacted_as_its_own_command(self):
        for raw in (
            """x="$(gpg --passphrase 'a"b LEAK' -d f)\"""",
            """x="$(curl -u 'me:a"b LEAK' https://h)\"""",
            """x="$(curl -H 'Cookie: a=b' -d "API_KEY=two LEAK" https://h)\"""",
            """x="`mysql -p'a"b LEAK' db`\"""",
            """x="$(ssh h "$(cat "f") --token 'two LEAK'")\"""",
            """sig="$(curl -H 'Authorization: Signature keyId="k",signature="LEAK"' https://h)\"""",
            """x="$(curl -H 'Cookie: prefs="a b"; sid=LEAK' https://h)\"""",
        ):
            for text in (raw, "a='" + raw.replace("'", "'\\''") + "'"):
                with self.subTest(text=text):
                    redacted = fixit_ai.redact_aliases(text)
                    self.assertNotIn("LEAK", redacted)
                    self.assertFalse(fixit_ai.has_secrets(redacted), redacted)
        self.assertEqual(
            fixit_ai.redact_secrets("""x="$(app --token 'a"b c' go)"; echo "$(date "+%s")\""""),
            """x="$(app --token '[REDACTED]' go)"; echo "$(date "+%s")\"""",
        )
        self.assertEqual(
            fixit_ai.redact_secrets("""curl -u "$(echo "me"):x y" https://h"""),
            """curl -u "$(echo "me"):[REDACTED]" https://h""",
        )
        for raw in ("""echo "$(git log --format='%h' | awk '{print $1}')\"""",
                    """echo "$(basename "$(pwd)")" `date '+%F'` $((1 + 2)) "$(unclosed 'x'"""):
            with self.subTest(raw=raw):
                self.assertEqual(fixit_ai.redact_secrets(raw), raw)

    def test_curl_login_inside_a_command_substitution_is_redacted(self):
        for raw in (
            """curl -u "$(echo 'me:LEAK')" https://h""",
            """curl -u "`echo 'me:LEAK'`" https://h""",
            """curl -u "pre$(echo 'me:LEAK')" https://h""",
            """curl -u $(echo 'me:LEAK') https://h""",
        ):
            for text in (raw, "a='" + raw.replace("'", "'\\''") + "'"):
                with self.subTest(text=text):
                    self.assertNotIn("LEAK", fixit_ai.redact_aliases(text))
                    self.assertNotIn("LEAK", fixit_ai.redact_secrets(text))
        for raw in ("""curl -u "$(cat 'login')" https://h""", """curl -u "$(op read 'op://v/x')" https://h"""):
            with self.subTest(raw=raw):
                self.assertEqual(fixit_ai.redact_secrets(raw), raw)

    def test_escaped_substitutions_are_redacted_at_their_own_quoting_level(self):
        def alias(text):
            return "a='" + text.replace("'", "'\\''") + "'"

        for raw, expected in (
            (r'''x="`curl -u \"me:pa&LEAK\" h`"''', r'''x="`curl -u \"me:[REDACTED]\" h`"'''),
            (r'''x="`curl -u \"$USER:pa&LEAK\" h`"''', r'''x="`curl -u \"$USER:[REDACTED]\" h`"'''),
            (r'''x=`sh -c "curl -u \\"me:pa&LEAK\\" h"`''', r'''x=`sh -c "curl -u \\"me:[REDACTED]\\" h"`'''),
            (r'''x="$(y=`curl -H "X-Api-Key: a\\"LEAK" h`; app --token "a\"b LEAK")"''',
             r'''x="$(y=`curl -H "X-Api-Key: [REDACTED]" h`; app --token "[REDACTED]")"'''),
            (r'''ssh h "echo $HOME \$X; x=\"\$(curl -d \"password=two LEAK\" h)\""''',
             r'''ssh h "echo $HOME \$X; x=\"\$(curl -d \"password=[REDACTED]\" h)\""'''),
            (r'''ssh h "x=\`app --token \"two LEAK\"\`"''', r'''ssh h "x=\`app --token \"[REDACTED]\"\`"'''),
            (r'''x="$(y=`curl -H "X-Api-Key: a;LEAK" h`; app --token "a\"b LEAK")"''',
             r'''x="$(y=`curl -H "X-Api-Key: [REDACTED]" h`; app --token "[REDACTED]")"'''),
            (r'''x="$(curl -u \"me:pa&LEAK\" h)"''', 'x="$([REDACTED])"'),
            (r'''x="$(curl -u \"me:a\\\"b LEAK\" h)"''', 'x="$([REDACTED])"'),
            (r'''x="$(echo \"; mysql -p'a\"b LEAK' db)"''', 'x="$([REDACTED])"'),
            (r'''x="$(echo '`'; curl -u \"me:pa&LEAK\" "$URL"; echo '`')"''', 'x="$([REDACTED])"'),
            (r'''x="$(curl -s h | tr -d \" | cut -d: -f2)"''', r'''x="$(curl -s h | tr -d \" | cut -d: -f2)"'''),
            (r'''x="`curl -u \"me:pa&LEAK\" "https://h"`"''', 'x="`[REDACTED]`"'),
            (r'''x="`curl -u \"me:pa&LEAK\" h | tr -d ',"'`"''', 'x="`[REDACTED]`"'),
            (r'''x="$(curl -u \"me:pa&LEAK\" h | tr -d ',"')"''', 'x="$([REDACTED])"'),
            (r'''x="$(curl -u \"me:two LEAK\" "$URL")"''', 'x="$([REDACTED])"'),
            (r'''x="$(y=`curl -u \"me:pa&LEAK\" h` "$URL")"''', 'x="$(y=`[REDACTED]` "$URL")"'),
            (r'''ssh h 'curl -d \"password=two LEAK\" h' "$U"''', '''ssh h '[REDACTED]' "$U"'''),
            (r'''ssh h 'echo \"hi\"' "$U"''', r'''ssh h 'echo \"hi\"' "$U"'''),
            (r'''x="$(ssh h "app --token \"two LEAK\"" | tr -d ',"')"''',
             r'''x="$(ssh h "app --token \"[REDACTED]\"" | tr -d ',"')"'''),
            (r'''x="`cat "f"; app --token \"two LEAK\"`"''', 'x="`[REDACTED]`"'),
            (r'''x="`git log --format=\"%h\" "x"`"''', r'''x="`git log --format=\"%h\" "x"`"'''),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(fixit_ai.redact_secrets(raw), expected)
                self.assertEqual(fixit_ai.redact_secrets(expected), expected)
                self.assertEqual(fixit_ai.redact_aliases(alias(raw)), alias(expected))

    def test_lone_quote_after_a_label_does_not_expose_a_later_argument(self):
        for raw in (
            """grep 'password="' f; ssh h "mysql -u root -pLEAK db\"""",
            """curl -s h | grep -o 'token="[a-z]*'; curl -H "Cookie: sid=LEAK" h""",
            """curl -d "user=me&password='A" h; curl -H 'Cookie: theme=dark; sid=LEAK' h""",
            """awk -F'token="' "{print $2}" f; curl -H "Cookie: sid=LEAK" h""",
        ):
            for text in (raw, "a='" + raw.replace("'", "'\\''") + "'"):
                with self.subTest(text=text):
                    self.assertNotIn("LEAK", fixit_ai.redact_aliases(text))
                    self.assertNotIn("LEAK", fixit_ai.redact_secrets(text))

    def test_substitution_without_a_login_or_cookie_is_not_a_secret(self):
        for raw in (
            """curl -u $(op read "op://v/x/login") https://h""",
            """curl -u `pass show "x"` https://h""",
            """curl -u "$(id -un)" -o "$(basename "$f")" https://h""",
            """curl -H "Cookie: $(cat 'jar')" https://h""",
            """echo "cookie: $(date "+%F")\"""",
        ):
            for text in (raw, "a='" + raw.replace("'", "'\\''") + "'"):
                with self.subTest(text=text):
                    self.assertEqual(fixit_ai.redact_aliases(text), text)
        for raw in (
            """curl -u $(op read "x"):LEAK https://h""",
            """curl -H "Cookie: $(printf 's=%s' "LEAK")" https://h""",
            """curl -H "Cookie: sid=$(app 'x' LEAK)" https://h""",
        ):
            with self.subTest(raw=raw):
                self.assertNotIn("LEAK", fixit_ai.redact_secrets(raw))

    def test_every_curl_login_is_redacted(self):
        for raw in (
            """curl -U p:"x" -u me:"LEAK" https://h""",
            """curl --proxy-user 'p:x' -u me:'LEAK' https://h""",
            """curl -u "me:[REDACTED] LEAK" https://h""",
            """curl -u me:"[REDACTED] 'LEAK'" https://h""",
            """curl -u me:"[REDACTED]"'LEAK' https://h""",
            """curl -u "me:[REDACTED]"'LEAK' https://h""",
        ):
            for text in (raw, "a='" + raw.replace("'", "'\\''") + "'"):
                with self.subTest(text=text):
                    redacted = fixit_ai.redact_aliases(text)
                    self.assertNotIn("LEAK", redacted)
                    self.assertFalse(fixit_ai.has_secrets(redacted), redacted)

    def test_find_print_option_in_an_alias_is_not_a_password(self):
        for raw in ("sh -c 'find /etc/mysql -print0'", "find /etc/mysql -print0"):
            text = "a='" + raw.replace("'", "'\\''") + "'"
            with self.subTest(text=text):
                self.assertEqual(fixit_ai.redact_aliases(text), text)

    def test_mysql_password_that_looks_like_a_find_option_is_redacted(self):
        for raw in ("mysql -prune db", "sudo /usr/bin/mysql -u root -pv", "cd x; PORT=1 mysqldump -path db",
                    "a='mysql -prune db'", "sh -c 'mysql -prune db'", "sudo -u root mysql -prune db",
                    "ssh h mysql -prune db", 'A="b c" mysql -prune db',
                    "find /etc/mysql -exec mysql -prune db \\;"):
            with self.subTest(raw=raw):
                self.assertIn("-p[REDACTED]", fixit_ai.redact_secrets(raw))

    def test_secrets_near_values_spliced_into_quoted_json_are_redacted(self):
        body = """curl -d '{"user":"'"$U"'","password":"'"$P"'"}' h"""
        for raw in (
            body + '; ssh h "mysql -u root -pLEAK db"',
            body + '; sshpass -p "a LEAK" ssh h',
            body[:-1] + '-u "me:pa LEAK" https://example.com',
            """curl -d '{"password":"'"LEAK"'"}' h""",
            """curl -d '{"password":"'LEAK'"}' h""",
            """curl -d '{"password":"'"$P"'LEAK"}' h""",
            """curl -d '{"user":"'"$U"'","password":"two LEAK'"$P"'"}' h""",
            """jq -n '{"token":"'LEAK'", "password":"'"$P"'"}' | sshpass -p "a LEAK" ssh h""",
            """mysql -e 'token="'LEAK'", secret="'"$P"'two LEAK"' f""",
            """sed -i 's/a="'"$U"'" password=".*"/password="'"$P"'"/' f; ssh h 'mysql -u root -pLEAK db'""",
            """grep "^"'token="' f; curl -H "Cookie: sid=LEAK" h""",
            """grep $x'password="' f; ssh h "mysql -u root -pLEAK db\"""",
            """curl -d '{"password":"pre'$V'LEAK"}' h""",
            """curl -d '{"password":"pre'"$(date)"'LEAK"}' h""",
            """curl -d '{"password":"'$(cat f)'LEAK"}' h""",
            """curl -d '{"password":"'`cat f`'LEAK"}' h""",
            "curl --token=$(cat f)LEAK h",
            "kill `pgrep -f token=k1`; mysql -h `hostname` -u root -pLEAK db",
            "T=`login --password k1`; curl h/`date +%F` -u me:LEAK",
            "use `--password k1` not `mysql -u root -pLEAK db`",
            "curl -H 'X-Api-Key: k1' \\\n  -u me:LEAK https://example.com",
            "mysql -h x \\\n  -pLEAK db",
            "sshpass \\\n  -p LEAK ssh h",
            r"""curl -d "{\"user\":\""$U"\",\"password\":\"two LEAK\"}" h""",
            r"""curl -d "{\"password\":\""LEAK"\"}" h""",
            """sh -c 'curl -H '"'"'X-Api-Key: two LEAK'"'"' h'""",
            "sh -c \"read -p 'Password: ' p; curl -u 'me:two LEAK' h\"",
            "sh -c \"cd x\ncurl -d 'password='\\\"two LEAK\\\"'&user=me' h\"",
            "read -sp 'Password: ' P; ssh h 'mysql -u root -pLEAK db'",
            "grep 'password:' f; ssh h 'mysql -u root -pLEAK db'",
            "curl -H 'Authorization: Bearer '$K h; ssh h 'mysql -u root -pLEAK db'",
            "curl -H 'X-Api-Key: '$K -u 'me:two LEAK' h",
            "curl -d 'password='$P h; ssh h 'mysql -u root -pLEAK db'",
        ):
            for text in (raw, "a='" + raw.replace("'", "'\\''") + "'", "a='" + raw.replace("'", "''") + "'"):
                with self.subTest(text=text):
                    self.assertTrue(fixit_ai.has_secrets(text))
                    self.assertNotIn("LEAK", fixit_ai.redact_secrets(text))

    def test_login_on_a_continued_line_of_a_multiline_alias_is_redacted(self):
        for text in (r"""a=$'curl -H "X-Api-Key: k1" \\\n  -u me:LEAK https://h'""",
                     r"""a=$'export TOKEN="k1"; mysql -h x \\\n  -pLEAK db'"""):
            with self.subTest(text=text):
                self.assertNotIn("LEAK", fixit_ai.redact_aliases(text))

    def test_login_at_the_start_of_a_continued_line_is_redacted(self):
        for raw in ("mysql -u root \\\n-pLEAK -h $(ssh -p2222 h hostname) db",
                    "echo $(mysql -u a \\\n-pLEAK db) $(mysql -u b -pX1 db)",
                    "curl -s \\\n-u me:LEAK h/$(curl -u a:b h)"):
            ansi = "a=$'" + raw.replace("\\", "\\\\").replace("\n", "\\n") + "'"
            for text in ("alias a='" + raw + "'", ansi):
                with self.subTest(text=text):
                    self.assertNotIn("LEAK", fixit_ai.redact_aliases(text))

    def test_literal_backtick_in_single_quotes_does_not_end_a_later_value(self):
        for raw in ("echo '`'; mysql -p`whoami`LEAK db",
                    "echo $'`'; mysql -pab`whoami`LEAK db",
                    "git commit -m 'use ` here'; curl -u me:`whoami`LEAK h",
                    "echo '`'; app --token `whoami`LEAK"):
            for text in (raw, "alias a='" + raw.replace("'", "'\\''") + "'"):
                with self.subTest(text=text):
                    self.assertTrue(fixit_ai.has_secrets(text))
                    self.assertNotIn("LEAK", fixit_ai.redact_secrets(text))
        self.assertEqual(fixit_ai.redact_secrets("echo '`'; echo `mysql -pLEAK`; ls"),
                         "echo '`'; echo `mysql -p[REDACTED]`; ls")

    def test_unclosed_substitutions_do_not_slow_redaction_down(self):
        for text in ("$(" * 20000, "`" + "$( " * 20000, '"' + '\\"' * 20000 + '"x'):
            with self.subTest(text=text[:10]):
                started = time.monotonic()
                self.assertEqual(fixit_ai.redact_secrets(text), text)
                self.assertLess(time.monotonic() - started, 5)

    def test_alias_that_was_cut_off_is_dropped(self):
        whole = "alias a='git status'\n"
        for cut in ("alias b='curl -u '\\''me:two LEAK", "b=$'cd x\\nLEAK", "alias b='cd x\nLEAK", 'b="LEAK'):
            with self.subTest(cut=cut):
                self.assertEqual(fixit_ai.redact_aliases(whole + cut), whole)
                self.assertEqual(fixit_ai.redact_aliases(cut), "")
        self.assertEqual(fixit_ai.redact_aliases(whole + "b=ls"), whole + "b=ls")

    def test_text_around_a_nested_secret_is_preserved(self):
        cases = (
            ("a='PGPASSWORD='\\''x y'\\'' psql; git status'",
             "a='PGPASSWORD='\\''[REDACTED]'\\'' psql; git status'"),
            ('a="echo \\$HOME; app --token \\"x y\\" go"',
             'a="echo \\$HOME; app --token \\"[REDACTED]\\" go"'),
            ("a=$'printf \\e[0m \\\\d\\napp --token \\'x y\\' go'",
             "a=$'printf \\e[0m \\\\d\\napp --token \\'[REDACTED]\\' go'"),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(fixit_ai.redact_secrets(raw), expected)

    def test_nested_quotes_without_secrets_are_unchanged(self):
        for raw in (
            "a='don'\\''t '\\'\\'' x'",
            "a=\\''x y'\\'' z'",
            "a=$'one\\ntwo \\'x\\' \\e[0m'",
            "a='find /etc/mysql -name '\\''*.cnf'\\'' -print'",
            "a='sh -c '\\''find /etc/mysql -print'\\'",
        ):
            with self.subTest(raw=raw):
                self.assertEqual(fixit_ai.redact_secrets(raw), raw)

    def test_ordinary_commands_are_not_mistaken_for_credentials(self):
        for raw in (
            "docker run -u 1000:1000 image",
            'grep "password=" file.txt',
            "ansible-playbook --private-key ~/.ssh/id_rsa site.yml",
            "psql --no-password db",
            "curl http://localhost:3000/@scope/pkg",
            "git clone https://user@bitbucket.org/a/b",
            "git clone git@github.com:a/b",
            "PWD=/tmp OLDPWD=/tmp make",
            "mysql -u root -p db",
            "cd /tmp; pwd",
            "bypass=1",
            "docker run --name mysql -p3306:3306 -d mysql:8",
            "docker run --name mysql -p127.0.0.1:3306:3306 -d mysql:8",
            "mysql -h db -P3306",
            "npm run cookie:clear",
            "docker run --name mysql -p3306 mysql",
            "find . -name mysql -print",
            'git commit -m "cookie: fix parse"',
            "ansible-playbook --ask-pass x.yml",
            "curl -fsSLu http://localhost:3000",
            "http://localhost:${PORT:-3000}/@scope/pkg",
            "https://localhost:8080/users/bob@example.com",
            "https://example.com:443?next=/@scope/pkg",
            "http://localhost:$PORT/@scope/pkg",
            "tool --private-key keys/id.pem",
            "find /etc/mysql -print",
            "find /etc/mysql -print0|xargs -0 ls",
            "find . -path ./mysql -prune -o -print",
            "find /var/lib/mysql -perm 644",
            "sudo -u root find /etc/mysql -print",
            "find / \\( -path /var/lib/mysql -o -path /proc \\) -prune -o -print",
            "x=$(find /etc/mysql -print)",
            "read -sp 'Password: ' P",
            "a='read -sp '\\''Password: '\\'' P; export P'",
            "grep 'password:' f",
            'echo "$(find /etc/mysql -print)"',
            "mkdir /srv/mysql -pv",
            'curl --user-agent="Mozilla/5.0 (X11; rv:10)" https://example.com',
            "curl --user-agent=foo:bar https://example.com",
            "http://localhost:$PORT/users/@me",
            "http://localhost:${PORT}/users/@me",
            "http://localhost:${API_PORT:-3000}/users/@me",
            "http://localhost:${P:-3000}/users/@me",
        ):
            with self.subTest(raw=raw):
                self.assertEqual(fixit_ai.redact_secrets(raw), raw)

    def test_repetitive_input_is_redacted_in_bounded_time(self):
        started = time.monotonic()
        for chunk in ("--a-", "A_", "curl -u ", "http://", "a://b:", "API_KEY='", "pass",
                      "Cookie:a=b;", "a://", "--password-"):
            fixit_ai.redact_secrets(chunk * (8000 // len(chunk)))
        for chunk in ("$''", "'a'", '"a"', "\\\\", "$'\\'", "$a"):
            fixit_ai.redact_secrets("a=" + chunk * (8000 // len(chunk)) + '"')
        for opening, closing in (('"$(', ')"'), ("$('", "')"), ("`'", "'`")):
            nested = opening * 1000 + "--token x" + closing * 1000
            self.assertNotIn("--token x", fixit_ai.redact_secrets(nested))
        self.assertLess(time.monotonic() - started, 10)

    def test_multiple_values_are_fully_redacted(self):
        raw = "API_KEY='first value' password: \"second value\" https://u:third@host/x"
        expected = (
            "API_KEY='[REDACTED]' password: \"[REDACTED]\" "
            "https://u:[REDACTED]@host/x"
        )
        self.assertEqual(fixit_ai.redact_secrets(raw), expected)


class TestRepairFailedLine(unittest.TestCase):
    def test_repaired_filename_is_one_literal_argument(self):
        import shlex
        for name in ("document file.txt", "document*.txt", "document'file.txt", 'document$HOME.txt'):
            original = name.replace(" ", "").replace("*", "").replace("'", "").replace("$", "")
            result = fixit_ai.repair_failed_line("cat " + original, ["cat"], candidates=[name])
            self.assertEqual(result[0], "edit")
            self.assertEqual(shlex.split(result[3]), ["cat", original])

    def test_preserves_shell_syntax_around_repaired_span(self):
        raw = 'cat "dcoument.txt" | wc -c > "$OUT" && printf "$KEEP"'
        repaired = fixit_ai.repair_failed_line(raw, ["cat"], ["document.txt"])
        self.assertEqual(
            repaired,
            (
                "run",
                "dcoument.txt",
                "document.txt",
                'cat "document.txt" | wc -c > "$OUT" && printf "$KEEP"',
            ),
        )

    def test_preserves_single_quotes(self):
        raw = "cat 'dcoument.txt' || printf failed"
        repaired = fixit_ai.repair_failed_line(raw, ["cat"], ["document.txt"])
        self.assertEqual(repaired[3], "cat 'document.txt' || printf failed")

    def test_simple_line_uses_argv_execution(self):
        repaired = fixit_ai.repair_failed_line("cat dcoument.txt", ["cat"], ["document.txt"])
        self.assertEqual(repaired, ("argv", "dcoument.txt", "document.txt", "cat document.txt"))

    def test_assignment_and_tilde_keep_shell_execution(self):
        raw = "MODE=test cat dcoument.txt ~/archive"
        repaired = fixit_ai.repair_failed_line(raw, ["cat"], ["document.txt"])
        self.assertEqual(repaired, ("run", "dcoument.txt", "document.txt", "MODE=test cat document.txt ~/archive"))

    def test_escaped_word_requires_editing(self):
        raw = r"cat dcoument\ file.txt"
        repaired = fixit_ai.repair_failed_line(raw, ["cat"], ["document file.txt"])
        self.assertEqual(repaired, ("edit", "dcoument file.txt", "document file.txt", raw))

    def test_complex_repair_does_not_insert_untrusted_filename_syntax(self):
        candidates = (
            ("target", "tar;get"),
            ("tar(x)get", "tar$(x)get"),
            ("target", "tar`get"),
            ("target", "tar get"),
            ("target", "tar'get"),
            ("target", 'tar"get'),
            ("target", "tar*get"),
            ("target", "tar?get"),
            ("target", "tar[get"),
        )
        for operator in ("| wc -c", "> output"):
            for typo, candidate in candidates:
                raw = f"cat '{typo}' {operator}"
                with self.subTest(operator=operator, candidate=candidate):
                    self.assertEqual(
                        fixit_ai.repair_failed_line(raw, ["cat"], [candidate]),
                        ("edit", typo, candidate, raw),
                    )

    def test_does_not_repair_inside_expansion(self):
        raw = 'cat "$DIR/dcoument.txt"'
        self.assertIsNone(fixit_ai.repair_failed_line(raw, ["cat"], ["document.txt"]))

    def test_rejects_non_safe_command(self):
        self.assertIsNone(fixit_ai.repair_failed_line("rm dcoument.txt", ["cat"], ["document.txt"]))


class TestExtract(unittest.TestCase):
    def test_outer_quotes_and_literal_argument(self):
        self.assertEqual(fixit_ai.extract('"ls -la"'), 'ls -la')
        self.assertEqual(fixit_ai.extract("ls 'file name'"), "ls 'file name'")

    def test_shell_supplied_names(self):
        from unittest.mock import patch
        with patch.dict(os.environ, {"FX_COMMAND_NAMES": "my_alias\nmy_function"}):
            self.assertEqual(fixit_ai.extract("my_alias status"), "my_alias status")
            self.assertEqual(fixit_ai.extract("my_function argument"), "my_function argument")

    def test_simple_command(self):
        self.assertEqual(fixit_ai.extract("ls -la"), "ls -la")

    def test_strips_markdown_fence(self):
        self.assertEqual(fixit_ai.extract("```bash\nls -la\n```"), "ls -la")

    def test_backtick_candidate(self):
        out = fixit_ai.extract("You can use `find . -name reno` to locate it.")
        self.assertEqual(out, "find . -name reno")

    def test_prose_lines_skipped(self):
        out = fixit_ai.extract("Here is the command you need\nls -la")
        self.assertEqual(out, "ls -la")

    def test_danger_prefix_preserved(self):
        out = fixit_ai.extract("# DANGER: deletes files\nrm -rf ./build")
        self.assertEqual(out, "# DANGER: deletes files\nrm -rf ./build")

    def test_comment_only_returns_empty(self):
        self.assertEqual(fixit_ai.extract("# just a comment"), "")

    def test_empty_input(self):
        self.assertEqual(fixit_ai.extract(""), "")

    def test_url_in_backticks_ignored(self):
        out = fixit_ai.extract("`https://example.com/docs`")
        self.assertEqual(out, "")

    def test_fence_with_language_and_surrounding_prose(self):
        out = fixit_ai.extract("Sure! Here you go:\n```sh\ngit status\n```\nHope that helps")
        self.assertEqual(out, "git status")

    def test_last_backtick_candidate_wins(self):
        out = fixit_ai.extract("Run `ls -la` or better `git status`")
        self.assertEqual(out, "git status")

    def test_backtick_unknown_head_with_space_accepted(self):
        out = fixit_ai.extract("try `gcloud compute instances list` now")
        self.assertEqual(out, "gcloud compute instances list")

    def test_backtick_single_word_unknown_head_rejected(self):
        out = fixit_ai.extract("the `foobar` command")
        self.assertEqual(out, "")

    def test_backtick_quotes_stripped(self):
        out = fixit_ai.extract('use `"ls -la"` here')
        self.assertEqual(out, "ls -la")

    def test_unknown_head_multiline_fallback(self):
        out = fixit_ai.extract("gcloud compute instances list")
        self.assertEqual(out, "gcloud compute instances list")

    def test_single_word_unknown_head_returns_empty(self):
        self.assertEqual(fixit_ai.extract("blahblah"), "")

    def test_prose_variants_skipped(self):
        out = fixit_ai.extract("We can fix this\nUse the following\nls -la")
        self.assertEqual(out, "ls -la")

    def test_prose_case_insensitive(self):
        out = fixit_ai.extract("THE answer is\nls -la")
        self.assertEqual(out, "ls -la")

    def test_danger_without_following_command(self):
        out = fixit_ai.extract("# DANGER: deletes everything")
        self.assertEqual(out, "")

    def test_danger_not_first_line(self):
        out = fixit_ai.extract("Here is the fix\n# DANGER: wipes data\nrm -rf /tmp/x")
        self.assertEqual(out, "# DANGER: wipes data\nrm -rf /tmp/x")

    def test_danger_stays_attached_to_backticked_command(self):
        out = fixit_ai.extract(
            "# DANGER: wipes data\n`rm -rf /tmp/x`\nSafer option: `ls /tmp/x`"
        )
        self.assertEqual(out, "# DANGER: wipes data\nrm -rf /tmp/x")

    def test_danger_requires_a_command_next(self):
        out = fixit_ai.extract("# DANGER: wipes data\nThis would delete the directory")
        self.assertEqual(out, "")

    def test_unknown_prose_is_not_a_command(self):
        self.assertEqual(fixit_ai.extract("Certainly delete all generated files"), "")

    def test_known_single_word_command_is_accepted(self):
        self.assertEqual(fixit_ai.extract("date"), "date")

    def test_whitespace_only_input(self):
        self.assertEqual(fixit_ai.extract("   \n\t\n  "), "")

    def test_unclosed_fence(self):
        self.assertEqual(fixit_ai.extract("```bash\nls -la"), "ls -la")

    def test_lines_with_backticks_stripped(self):
        self.assertEqual(fixit_ai.extract("`git status`"), "git status")


class TestParsePayload(unittest.TestCase):
    def test_plain_text_passthrough(self):
        self.assertEqual(fixit_ai.parse_payload("ls -la", "plain"), "ls -la")

    def test_empty(self):
        for provider in ("plain", "chat", "anthropic", "gemini", "opencode", "claude",
                         "antigravity"):
            self.assertEqual(fixit_ai.parse_payload("", provider), "")
            self.assertEqual(fixit_ai.parse_payload("   \n  ", provider), "")

    def test_openrouter_chat_completion(self):
        body = json.dumps({
            "choices": [{"message": {"role": "assistant", "content": "ls -la"}}]
        })
        self.assertEqual(fixit_ai.parse_payload(body, "chat"), "ls -la")

    def test_chat_visible_text_parts_are_joined(self):
        body = json.dumps({
            "choices": [{"message": {"content": [
                {"type": "text", "text": "git"},
                {"type": "text", "text": " status"},
            ]}}]
        })
        self.assertEqual(fixit_ai.parse_payload(body, "chat"), "git status")

    def test_error_payload_reports_and_returns_empty(self):
        import io
        from contextlib import redirect_stderr
        body = json.dumps({"error": {"message": "invalid api key"}})
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            self.assertEqual(fixit_ai.parse_payload(body, "chat"), "")
        self.assertIn("AI error: invalid api key", stderr.getvalue())

    def test_opencode_stream_fragments_preserve_token_order(self):
        lines = "\n".join([
            json.dumps({"type": "step_start", "reasoning": "rm -rf /"}),
            json.dumps({"type": "text", "part": {"type": "text", "text": "git"}}),
            json.dumps({"type": "text", "part": {"type": "text", "text": " status"}}),
        ])
        self.assertEqual(fixit_ai.parse_payload(lines, "opencode"), "git status")

    def test_opencode_requires_text_event(self):
        line = json.dumps({"type": "reasoning", "part": {"type": "text", "text": "rm -rf /"}})
        self.assertEqual(fixit_ai.parse_payload(line, "opencode"), "")

    def test_invalid_json_fails_closed(self):
        raw = "{not valid json"
        self.assertEqual(fixit_ai.parse_payload(raw, "chat"), "")

    def test_error_string_payload(self):
        body = json.dumps({"error": "rate limited"})
        self.assertEqual(fixit_ai.parse_payload(body, "chat"), "")

    def test_error_with_choices_still_fails_closed(self):
        body = json.dumps({
            "error": {"message": "partial"},
            "choices": [{"message": {"content": "ls -la"}}],
        })
        self.assertEqual(fixit_ai.parse_payload(body, "chat"), "")

    def test_opencode_error_midstream_aborts(self):
        lines = "\n".join([
            json.dumps({"type": "text", "part": {"type": "text", "text": "ls"}}),
            json.dumps({"error": {"message": "boom"}}),
        ])
        self.assertEqual(fixit_ai.parse_payload(lines, "opencode"), "")

    def test_hidden_reasoning_is_never_visible_chat_output(self):
        body = json.dumps({
            "choices": [{"message": {"content": "  ", "reasoning": "ls -la"}}]
        })
        self.assertEqual(fixit_ai.parse_payload(body, "chat"), "  ")

    def test_reasoning_details_are_never_visible_chat_output(self):
        body = json.dumps({
            "choices": [{"message": {"content": "", "reasoning_details": [
                {"text": "rm -rf /"}
            ]}}]
        })
        self.assertEqual(fixit_ai.parse_payload(body, "chat"), "")

    def test_reasoning_that_exhausts_the_token_limit_is_reported(self):
        for content in (None, ""):
            with self.subTest(content=content):
                raw = json.dumps({"choices": [
                    {"finish_reason": "length", "message": {"content": content}},
                ]})
                stderr = io.StringIO()
                with redirect_stderr(stderr):
                    self.assertEqual(fixit_ai.parse_payload(raw, "chat"), "")
                self.assertIn("token limit", stderr.getvalue())

    def test_unsupported_parameter_error_is_reported(self):
        raw = json.dumps({"error": {
            "message": "Unsupported parameter: 'max_tokens' is not supported with this model.",
            "code": "unsupported_parameter",
        }})
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            self.assertEqual(fixit_ai.parse_payload(raw, "chat"), "")
        self.assertIn("Unsupported parameter: 'max_tokens'", stderr.getvalue())

    def test_choices_missing_message(self):
        body = json.dumps({"choices": [{}]})
        self.assertEqual(fixit_ai.parse_payload(body, "chat"), "")

    def test_empty_choices_array(self):
        body = json.dumps({"choices": []})
        self.assertEqual(fixit_ai.parse_payload(body, "chat"), "")

    def test_malformed_choices_shapes_fail_closed(self):
        payloads = [
            {"choices": "not-a-list"},
            {"choices": [None]},
            {"choices": [{"message": "not-an-object"}]},
            {"choices": [{"message": {"content": {"text": "pwd"}}}]},
            {"choices": [{"message": {"content": [{"type": "text", "text": 7}]}}]},
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                self.assertEqual(fixit_ai.parse_payload(json.dumps(payload), "chat"), "")

    def test_claude_result_uses_only_visible_result(self):
        body = json.dumps({
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": "ls -la",
            "reasoning": "rm -rf /",
            "reasoning_details": [{"text": "rm -rf /"}],
            "session_id": "abc123",
        })
        self.assertEqual(fixit_ai.parse_payload(body, "claude"), "ls -la")

    def test_claude_error_result_is_not_executable(self):
        body = json.dumps({
            "type": "result", "subtype": "error", "is_error": True, "result": "rm -rf /"
        })
        self.assertEqual(fixit_ai.parse_payload(body, "claude"), "")

    def test_antigravity_stream_result_shape(self):
        body = "\n".join([
            json.dumps({"event": "assistant", "reasoning": "rm -rf /"}),
            json.dumps({
                "event": "result",
                "result": {"status": "SUCCESS", "response": "ls -la\n"},
            }),
        ])
        self.assertEqual(fixit_ai.parse_payload(body, "antigravity"), "ls -la\n")

    def test_antigravity_non_success_is_not_executable(self):
        body = json.dumps({
            "event": "result",
            "result": {"status": "FAILED", "response": "rm -rf /"},
        })
        self.assertEqual(fixit_ai.parse_payload(body, "antigravity"), "")

    def test_anthropic_uses_text_and_ignores_thinking(self):
        body = json.dumps({
            "content": [
                {"type": "thinking", "thinking": "rm -rf /"},
                {"type": "text", "text": "git"},
                {"type": "text", "text": " status"},
            ],
            "stop_reason": "end_turn",
        })
        self.assertEqual(fixit_ai.parse_payload(body, "anthropic"), "git status")

    def test_gemini_uses_visible_parts_and_ignores_thoughts(self):
        body = json.dumps({
            "candidates": [{"content": {"parts": [
                {"thought": True, "text": "rm -rf /"},
                {"text": "git"},
                {"text": " status"},
            ]}}]
        })
        self.assertEqual(fixit_ai.parse_payload(body, "gemini"), "git status")

    def test_provider_shape_is_not_guessed(self):
        body = json.dumps({"reasoning_details": [{"text": "rm -rf /"}]})
        for provider in ("chat", "anthropic", "gemini", "opencode", "claude",
                         "antigravity"):
            with self.subTest(provider=provider):
                self.assertEqual(fixit_ai.parse_payload(body, provider), "")

    def test_unknown_provider_kind_fails_closed(self):
        self.assertEqual(fixit_ai.parse_payload("ls -la", "mystery"), "")


class TestBodyCommand(unittest.TestCase):
    def _body(self, command, model):
        import io
        from contextlib import redirect_stdout
        os.environ.update({
            "FX_MODEL": model,
            "FX_SYS": "sys prompt",
            "FX_USER": "user prompt",
        })
        buf = io.StringIO()
        with redirect_stdout(buf):
            command()
        return json.loads(buf.getvalue())

    def _assert_messages(self, body):
        self.assertEqual(body["messages"][0], {"role": "system", "content": "sys prompt"})
        self.assertEqual(body["messages"][1], {"role": "user", "content": "user prompt"})

    def test_openrouter_body_uses_compatible_token_parameter(self):
        body = self._body(fixit_ai.cmd_body_openrouter, "test/model")
        self.assertEqual(body["model"], "test/model")
        self.assertEqual(body["max_tokens"], 4096)
        self.assertNotIn("max_completion_tokens", body)
        self._assert_messages(body)

    def test_openai_bodies_use_supported_token_parameter(self):
        for model in ("gpt-6-luna", "gpt-6.1-terra", "gpt-4o-mini"):
            with self.subTest(model=model):
                body = self._body(fixit_ai.cmd_body_openai, model)
                self.assertEqual(body["model"], model)
                self.assertEqual(body["max_completion_tokens"], 4096)
                self.assertNotIn("max_tokens", body)
                self._assert_messages(body)

    def test_body_anthropic_structure(self):
        os.environ.update({
            "FX_MODEL": "claude-sonnet-5-6",
            "FX_SYS": "sys prompt",
            "FX_USER": "user prompt",
        })
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            fixit_ai.cmd_body_anthropic()
        body = json.loads(buf.getvalue())
        self.assertEqual(body["model"], "claude-sonnet-5-6")
        self.assertEqual(body["max_tokens"], 4096)
        self.assertEqual(body["system"], "sys prompt")
        self.assertEqual(body["messages"], [{"role": "user", "content": "user prompt"}])

    def test_body_gemini_structure(self):
        os.environ.update({
            "FX_SYS": "sys prompt",
            "FX_USER": "user prompt",
        })
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            fixit_ai.cmd_body_gemini()
        body = json.loads(buf.getvalue())
        self.assertEqual(body["system_instruction"], {"parts": [{"text": "sys prompt"}]})
        self.assertEqual(
            body["contents"],
            [{"role": "user", "parts": [{"text": "user prompt"}]}],
        )

    def test_body_antigravity_structure(self):
        import io
        from contextlib import redirect_stdout
        old_stdin = sys.stdin
        sys.stdin = io.StringIO("user prompt")
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                fixit_ai.cmd_body_antigravity()
        finally:
            sys.stdin = old_stdin
        body = json.loads(buf.getvalue())
        self.assertEqual(body, {
            "event": "user",
            "message": {"content": "user prompt"},
        })


class TestExtractCommand(unittest.TestCase):
    def _run_extract(self, stdin_text, provider="plain"):
        import io
        from contextlib import redirect_stdout
        old_stdin = sys.stdin
        sys.stdin = io.StringIO(stdin_text)
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                fixit_ai.cmd_extract(provider)
        finally:
            sys.stdin = old_stdin
        return buf.getvalue()

    def test_extract_plain(self):
        self.assertEqual(self._run_extract("ls -la\n"), "ls -la\n")

    def test_extract_json_payload(self):
        body = json.dumps({"choices": [{"message": {"content": "git status"}}]})
        self.assertEqual(self._run_extract(body, "chat"), "git status\n")

    def test_extract_hidden_reasoning_prints_nothing(self):
        body = json.dumps({
            "choices": [{"message": {"content": "", "reasoning": "rm -rf /"}}]
        })
        self.assertEqual(self._run_extract(body, "chat"), "")

    def test_extract_no_command_prints_nothing(self):
        self.assertEqual(self._run_extract("just some prose"), "")

    def test_extract_empty_stdin(self):
        self.assertEqual(self._run_extract(""), "")


class TestProjHints(unittest.TestCase):
    def test_empty_dir_no_hints(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(fixit_ai.proj_hints(d), [])

    def test_package_json_scripts(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            Path(d, "package.json").write_text(
                json.dumps({"name": "app", "scripts": {"start": "node s.js", "dev": "vite"}}))
            hints = fixit_ai.proj_hints(d)
            self.assertEqual(hints, ["package.json scripts: start, dev"])

    def test_invalid_package_json_ignored(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            Path(d, "package.json").write_text("{broken")
            self.assertEqual(fixit_ai.proj_hints(d), [])

    def test_makefile_targets(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            Path(d, "Makefile").write_text("build:\n\tcc x.c\n\n.PHONY: test\ntest:\n\tpytest\n")
            hints = fixit_ai.proj_hints(d)
            self.assertEqual(hints, ["make targets: build, test"])

    def test_marker_files(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            Path(d, "docker-compose.yml").write_text("services: {}")
            Path(d, "go.mod").write_text("module x")
            hints = fixit_ai.proj_hints(d)
            self.assertEqual(hints, ["project files: docker-compose.yml, go.mod"])


class TestMain(unittest.TestCase):
    def test_main_defaults_to_extract(self):
        import io
        from contextlib import redirect_stdout
        old_argv, old_stdin = sys.argv, sys.stdin
        sys.argv = ["fixit-ai.py"]
        sys.stdin = io.StringIO("pwd\n")
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                fixit_ai.main()
        finally:
            sys.argv, sys.stdin = old_argv, old_stdin
        self.assertEqual(buf.getvalue(), "pwd\n")

    def _main_body(self, mode):
        import io
        from contextlib import redirect_stdout
        os.environ.update({"FX_MODEL": "m", "FX_SYS": "s", "FX_USER": "u"})
        old_argv = sys.argv
        sys.argv = ["fixit-ai.py", mode]
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                fixit_ai.main()
        finally:
            sys.argv = old_argv
        return json.loads(buf.getvalue())

    def test_main_openai_body_mode(self):
        body = self._main_body("body-openai")
        self.assertEqual(body["model"], "m")
        self.assertEqual(body["max_completion_tokens"], 4096)

    def test_main_legacy_body_alias_keeps_openrouter_compatibility(self):
        body = self._main_body("body")
        self.assertEqual(body["model"], "m")
        self.assertEqual(body["max_tokens"], 4096)


if __name__ == "__main__":
    unittest.main()
