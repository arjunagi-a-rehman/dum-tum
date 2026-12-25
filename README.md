# dum-tum

**Website:** https://arjunagi-a-rehman.github.io/dum-tum/

[![npm version](https://img.shields.io/npm/v/dum-tum.svg)](https://www.npmjs.com/package/dum-tum)
[![license](https://img.shields.io/npm/l/dum-tum.svg)](LICENSE)
[![CI](https://github.com/arjunagi-a-rehman/dum-tum/actions/workflows/ci.yml/badge.svg)](https://github.com/arjunagi-a-rehman/dum-tum/actions/workflows/ci.yml)

**The shell fixer with no trigger key.** Just type what you mean and press Enter.

```bash
$ sl
# → runs ls

$ list all files
…asking openrouter
→ ls -la
[Enter] run  ·  [e] edit  ·  [n] cancel
```

No `f`. No `??`. No `sgpt "..."`. No mode switch. You type into your shell the way you already do, and the shell figures out what you meant.

macOS + Linux · zsh + bash · MIT

```bash
npx dum-tum@latest
```

---

## Why this is different

Every other terminal fixer makes you *ask* for help. That's the friction — you have to notice you're stuck, remember the tool exists, and invoke it.

| Tool | How you invoke it |
| --- | --- |
| thefuck | run the command, then type `fuck` |
| pay-respects | run the command, then press `F` |
| ShellGPT | `sgpt "list all files"` |
| ai-shell | `ai list all files` |
| Copilot CLI | `gh copilot suggest "..."` |
| **dum-tum** | **you just type. Enter.** |

dum-tum hooks `accept-line` — the moment you press Enter, before your shell rejects anything. Typos get fixed locally and instantly. Plain English that starts with an unknown command can be offered to AI. The first time you use a provider, you see the exact request and approve it; later requests go straight to the answer. Everything else runs exactly as it always did.

When an AI suggestion needs confirmation, Enter submits it through your shell's normal line editor, `e` leaves it in the buffer for editing, and `n` cancels it.

The second difference: **it doesn't demand another API key.** Supported `opencode` and `claude` (Claude Code) versions can use your existing login. Antigravity is also available with an explicit warning because it lacks a verified no-tools boundary; Codex is currently refused. OpenRouter is there if you'd rather bring a key. Local-only mode works with no AI at all.

---

## What it does

| You type | What happens |
| --- | --- |
| `sl` | auto-runs `ls` — local, offline, instant |
| `gti status` | close match, but not read-only → **confirms first** |
| `kil 1234` | **never** auto-runs `kill` — confirm prompt only |
| `cat dcoument.txt` | fuzzy-matches the filename on safe commands |
| `list all files` | AI suggests `ls -la` → you confirm |
| `create a python venv` | AI suggests the command → you confirm |
| `fix` | AI-corrects whatever just failed |

**Stage 1** is local fuzzy matching: instant, offline, never touches the network.
**Stage 2** is optional AI, and it *never* auto-runs. Enter to run, `e` to edit, `n` to cancel.

---

## Install or update

**macOS, Ubuntu, Debian, Fedora, Arch:**

```bash
npx dum-tum@latest
```

Or without Node:

```bash
curl -fsSL https://raw.githubusercontent.com/arjunagi-a-rehman/dum-tum/main/install.sh | bash
```

The installer detects your login shell, installs deps, finds available CLI providers on your PATH, offers supported providers and models, smoke-tests it, and writes your rc file. The network smoke test sends only a fixed diagnostic task, with no local context. Then:

```bash
source ~/.zshrc   # or open a new tab
sl
list all files
```

Running the installer again updates the scripts in `~/.local/share/fixit` and replaces the existing marked config block instead of adding a duplicate. Reload the adapter in the active shell after an update, or temporarily remove its hooks and bindings without disturbing integrations that were already installed:

```bash
dum_tum_reload
dum_tum_unload
```

**Non-interactive:**

```bash
./install.sh --yes --provider opencode --model anthropic/claude-sonnet-5-6
./install.sh --yes --provider antigravity
./install.sh --yes --provider openrouter
./install.sh --yes --provider openai
./install.sh --yes --provider anthropic
./install.sh --yes --provider gemini
./install.sh --yes --provider none          # local typo fixing only
./install.sh --uninstall
```

For a key-based non-interactive install, provide only the environment variable matching the selected provider: `OPENROUTER_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `GEMINI_API_KEY` (`GOOGLE_API_KEY` is also accepted for Gemini). The removed `--key` option is rejected because command-line values are exposed in shell history and process arguments. To enter a key without echoing it, omit `--yes` and run with the provider only, such as `./install.sh --provider openai`; the installer uses a hidden terminal prompt.

`--skip-ai-test` prevents all provider CLI execution, live model discovery, authentication checks, and network smoke tests. The installer still verifies that a selected local CLI exists on `PATH`; storing a legacy Codex choice does not enable it at runtime; a key-based provider without its matching key is disabled. Choosing `--provider none` performs no AI-provider or model-network activity. Selecting Antigravity always displays its no-tools warning. The installer menu lists Antigravity when `agy` is on `PATH`, but preselects it only if it is already your provider. Codex is reported as unsupported and is not listed.

Requires `python3`, `curl`, and either zsh or Bash 4+.

| Shell | Support |
| --- | --- |
| zsh 5+ on macOS or Linux | Full Enter hook, confirmation, edit, and cancel behavior |
| Bash 4+ on Linux or macOS | Full Enter hook, confirmation, edit, and cancel behavior |
| macOS `/bin/bash` 3.2 | Local typo handling works; install Homebrew Bash 5 or use zsh for the Enter hook |

---

## Safety

This tool runs things in your shell. That deserves a straight answer about what it will and won't do.

- **Only read-only commands auto-run.** `ls`, `cat`, `pwd` and friends. Everything else asks.
- **AI output never auto-runs.** Ever. It always waits for Enter.
- **Failed-command AI is off by default.** Set `FX_AI_ON_FAIL=1` to offer AI help for eligible failures. The suggested command always needs a fresh Enter to run.
- **You approve each AI provider once.** The first request to a provider shows its name and the exact JSON payload, and nothing is sent until you press `y`. After that, requests to that provider are sent without asking. This includes most lines of two or more words that do not start with a known command, so a sentence typed by mistake can be sent too. dum-tum still asks when something in the request looked like a password or key and was replaced, and when you typed a single unknown word, because that could be a password. Set `FX_AI_CONFIRM=always` to approve every request. Approvals are saved in `~/.local/share/fixit/.ai-approved`; delete that file to be asked again.
- **Known secret shapes are blocked or redacted** before AI calls. This includes quoted, spaced, or partly quoted secret assignments; password, token, secret, and API-key flags and labels; authorization, API-key, and cookie headers; `curl -u`, `sshpass -p`, and `mysql -p` passwords; credentials embedded in URLs; and high-confidence provider-key formats such as `sk-…`, GitHub, AWS, Google, Slack, and GitLab tokens.
- **Local mode is fully offline.** Nothing leaves your machine, period.
- **Keys aren't passed as process arguments.** The installer accepts them through a hidden prompt or provider-specific environment variable, and HTTP credentials and request bodies reach `curl` through stdin rather than argv. As with any environment-based secret, another process with sufficient permission may still inspect the environment. Your rc file is `chmod 600` after install.

Before sending a prompt to a local CLI backend, dum-tum checks the provider's available controls. OpenCode runs in an empty temporary directory without external plugins and with deny-all tool and permission configuration. Claude runs in an empty temporary directory in safe, plan mode with no tools or MCP servers. Codex is currently refused because its sandbox does not establish a complete no-tools boundary. Antigravity runs with its terminal sandbox and slash-command expansion disabled, but some `agy` versions report that plan mode has no effect in this configuration. Antigravity therefore does not have a verified no-tools boundary; the installer displays an explicit warning before selecting it. Choose an HTTP provider, supported OpenCode, or supported Claude if you require that guarantee. The CLI executable itself remains trusted software with your user permissions.

To avoid Antigravity's startup cost on every prompt, dum-tum reuses one `agy` stream-json session and isolated temporary workspace per shell. The session stops on unload/reload, shell exit, or five minutes without a request; changing the model or reasoning effort restarts it. The `agy` conversation retains earlier requests during that session, so later prompts may include earlier context.

OpenCode passes its prompt as a CLI argument, which may be visible to other local users in the process table. Claude and Antigravity send prompts through stdin.

OpenAI requests always use `max_completion_tokens`, which OpenAI documents as the replacement for the deprecated `max_tokens`; reasoning models can reject the old name. OpenRouter requests keep `max_tokens`.

Antigravity readiness checks inspect CLI capabilities without sending a model prompt. Authentication and transport errors are reported by the actual AI request.

What AI mode sends: OS and shell, cwd, up to 20 directory names, bounded project script or Make target names, bounded aliases, and the task or failed input. Context is encoded as JSON data, and the exact redacted payload is shown whenever dum-tum asks for approval. Set `FX_AI_CONFIRM=always` to see it every time. Existing commands such as `find`, `open`, and `type` are left to the shell. Failed commands matching a known secret pattern are not sent; matching values in other context are redacted. Detection is heuristic: novel, obfuscated, fragmented, or unlabeled secrets may not be recognized (for example `password is hunter2` or `password:hunter2` written without a space), and filenames, aliases, command arguments, and natural-language prompts can still be sensitive. Do not include secrets in data you allow AI mode to send.

---

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `FX_PROVIDER` | `openrouter` | `openrouter` · `openai` · `anthropic` · `gemini` · `opencode` · `claude` · `antigravity` (warned) · `none`; legacy `codex` is refused |
| `FX_MODEL` | unset (provider default) | model id; the installer writes it only when you choose a model |
| `FX_VARIANT` | model default | reasoning effort (`low`/`medium`/`high`) |
| `FX_AI_TIMEOUT` | `90` | seconds before a CLI backend call and its descendants are killed |
| `FX_AI_ON_FAIL` | `0` | offer AI help for eligible failures |
| `FX_AI_CONFIRM` | `once` | `once` asks before the first request to each provider; `always` asks before every request |
| `OPENROUTER_API_KEY` | — | required only for `openrouter` |
| `OPENAI_API_KEY` | — | required only for `openai` |
| `ANTHROPIC_API_KEY` | — | required only for `anthropic` |
| `GEMINI_API_KEY` | — | required only for `gemini` (`GOOGLE_API_KEY` also works) |
| `FIXIT_HOME` | `~/.local/share/fixit` | install directory |

```bash
export FX_PROVIDER="opencode"
export FX_MODEL="anthropic/claude-sonnet-5-6"   # optional
```

Leave `FX_MODEL` unset unless you want one specific model. HTTP providers then use the default shipped with your dum-tum version, and CLI providers use their own default, so a retired model is replaced by updating instead of editing your rc file. The installer writes `FX_MODEL` only when you pass `--model`, set `FX_MODEL` yourself, or pick a model in the menu.

Reinstalling keeps a model you chose, with these exceptions:

- A saved model that an older installer wrote as its default is removed.
- A saved model belonging to a different provider than the one you are installing is not reused.
- For Antigravity, a saved model that `agy models` no longer lists is removed. For OpenCode, a model missing from `opencode models` only prints a warning. `--skip-ai-test` skips both checks.

`--model` is always kept as given. If the installer removes a saved model, run `unset FX_MODEL` or open a new terminal, because the current shell still exports the old value. The installer notes the removed model in its rc block, so running it again from an old terminal does not bring the model back.

### Retired models

Providers retire models over time. When the model in `FX_MODEL` no longer exists, Antigravity and Claude Code retry within the same time limit using that CLI's own default model, and dum-tum tells you so. OpenCode and the HTTP providers never switch models, because that could change the cost or which vendor receives your prompt; they print what to change instead. Quota, authentication, network, and timeout errors never cause a switch.

---

## How it works

```
Enter pressed
    │
    ├─ Unknown-command sentence?   → AI → confirm
    │
    ├─ Unknown command?
    │     multi-word English       → AI → confirm
    │     close typo + read-only   → auto-run
    │     close typo + anything    → confirm only
    │     else                     → AI → confirm
    │
    └─ Known command failed?
          typo'd file arg (safe)   → fix path + re-run
          multi-tool usage error   → AI → confirm (only with FX_AI_ON_FAIL=1)
```

The first request to each provider also asks before sending.

---

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| Nothing happens in bash | bash 3.2 is too old — `brew install bash`, or use zsh |
| `where is …` runs builtin `where` | update to latest — needs the accept-line hook |
| `…asking <provider>` then timeout | check network/VPN and provider auth; try another `FX_MODEL` |
| `the model used its whole token limit` | hidden reasoning counts toward the limit — choose a model that reasons less |
| Old behavior after update | restart the loaded shell with `exec zsh` or `exec bash` |
| Suggestion appears but Enter does not run it | update with `npx dum-tum@latest`, then run `exec zsh` or `exec bash` |
| `… is no longer available` or `… is unavailable` | the provider retired the model in `FX_MODEL`, or your account can't use it; remove that line from your rc file or set a current model ([details](#retired-models)) |
| `opencode`/`claude`/`codex`/`agy` not found | install the CLI and ensure it's on `PATH`, or switch to OpenRouter |

Quick diagnostic:

```bash
echo $SHELL; python3 --version; echo $FX_PROVIDER $FX_MODEL
command -v opencode; command -v claude; command -v codex; command -v agy
whence -w command_not_found_handler
```

---

## Development and tests

Run the complete local suite before submitting a change:

```bash
bash tests/run-tests.sh
```

The suite covers Python parsing and payloads, shared shell helpers, syntax, shellcheck, and real pseudo-terminal confirmation flows. Interactive tests run for shells available on the machine: zsh on macOS and Bash 4+ on Linux. See [CONTRIBUTING.md](CONTRIBUTING.md) for the cross-platform test command and contribution workflow.

Every pull request automatically runs both supported interactive paths in GitHub Actions: Bash 5 and zsh on Linux, plus native zsh on macOS.

---

## Manual install

```bash
git clone https://github.com/arjunagi-a-rehman/dum-tum.git
mkdir -p ~/.local/share/fixit
cp -R dum-tum/src/* ~/.local/share/fixit/
echo 'source "$HOME/.local/share/fixit/fixit.zsh"' >> ~/.zshrc
```

## Repo layout

| Path | Role |
| --- | --- |
| `src/fixit.zsh` · `src/fixit.bash` | shell adapters (hooks) |
| `src/fixit-common.sh` | shared fuzzy + AI core |
| `src/fixit-ai.py` · `src/fixit_ai/` | AI payload/extract helper (thin entry + implementation package) |
| `install.sh` | macOS + Linux installer |
| `bin/dum-tum.js` | `npx` entrypoint |
| `tests/test_shell_interactive.py` | PTY-level Zsh and Bash confirmation tests |
| `tests/` | full suite via `bash tests/run-tests.sh` |

## Project docs

- [Contributing and development](CONTRIBUTING.md)
- [Security policy](SECURITY.md)
- [Release process](RELEASING.md)
- [GitHub releases](https://github.com/arjunagi-a-rehman/dum-tum/releases)

## License

MIT. Use it, fork it, break it.
