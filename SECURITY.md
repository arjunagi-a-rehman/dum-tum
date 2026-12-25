# Security policy

dum-tum runs commands in the user's interactive shell and can send contextual data to a configured AI provider. Security reports are taken seriously.

## Reporting a vulnerability

Please use [GitHub private vulnerability reporting](https://github.com/arjunagi-a-rehman/dum-tum/security/advisories/new). Include the affected version, operating system, shell and version, provider, reproduction steps, and expected impact.

Do not include live API keys, access tokens, passwords, or other credentials. Replace them with clearly marked test values.

## Supported versions

Security fixes target the latest npm release and the current `main` branch. Users should update with:

```bash
npx dum-tum@latest
exec zsh          # or: exec bash
```

## Data and trust boundaries

- Local fuzzy matching does not contact an AI provider.
- AI requests can include OS and shell, cwd, directory entries, project scripts or Make targets, aliases, and user or failed-command input.
- Known secret shapes are redacted, but no redaction system is complete.
- API keys and HTTP bodies are sent to curl through stdin or files rather than command arguments.
- Prompts passed to some local CLI providers may be visible to other local users in the process table while the provider runs.
- Shell AI requests are sent to the configured provider without asking, and only from a terminal. Input that matches a known secret shape is not sent, but an unrecognized secret typed at the prompt can be. `FX_AI_CONFIRM=always` shows the provider and redacted JSON payload and requires approval before every request. Failed-command AI is off by default. Installer smoke tests send only a fixed diagnostic task, with no local context.
- AI suggestions require fresh confirmation before execution. Queued input, terminal controls, and active history event designators cannot authorize a different command.
- OpenCode and Claude require verified no-tools controls and run in an empty temporary directory. Codex is refused because its sandbox does not establish that boundary. Antigravity is optional and displays an installer warning: its terminal sandbox is enabled, but its plan mode may be ineffective and it does not have a verified no-tools boundary. Its per-shell session reuses an isolated temporary directory and retains conversation context until idle, unload, or shell exit.

Set `FX_PROVIDER=none` for local-only operation. Set `FX_AI_ON_FAIL=1` to offer AI assistance for eligible failures.
