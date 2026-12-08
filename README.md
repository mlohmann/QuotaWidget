# QuotaWidget

A lightweight macOS floating HUD and WidgetKit dashboard (`systemMedium` and `systemLarge`) that displays remaining quota across AI coding services.

## Features

- **Built-in providers**: Codex (`codex`), Gemini via Antigravity CLI (`gemini`), and Claude (`claude`).
- **Arbitrary custom services**: Add any additional service using the `command` provider (or multiple named profiles of any built-in provider).
- **Extensible provider registry**: Register new Python fetchers in `refresh.PROVIDERS`.
- **Interactive, repeatable setup**: Run `setup.py` anytime to add, edit, toggle, or remove services while preserving existing settings.
- **Local-only credentials**: Tokens and CLI auth stay in your local CLI config, environment, or macOS Keychain—never stored in `config.json` or this repository.

## Requirements

- macOS 14.0+
- Xcode Command Line Tools (`xcrun swiftc` and `codesign`)
- Python 3 (standard library only)

## Quick Start

1. Run the interactive service setup walkthrough:

   ```bash
   python3 setup.py
   ```

   This writes your local configuration to `~/Library/Application Support/QuotaWidget/config.json` (mode `0600`).

2. Build and install the app, widget, and background refresh LaunchAgent:

   ```bash
   python3 install.py
   ```

   Or run both steps together:

   ```bash
   python3 install.py --setup
   ```

3. Add **Quota Monitor** from the macOS Widget Gallery (Medium for 1–2 services, Large for up to 6 services) or use the floating HUD window directly.

> If `config.json` does not exist yet, QuotaWidget falls back to the legacy default of **Codex** and **Gemini** so existing installations keep working unchanged.

## Repeatable Setup & Manual Config

Re-run `python3 setup.py` at any time to adjust your setup:

- Existing services and custom fields are preserved unless you explicitly change or remove them.
- Pressing `Enter` keeps current values.
- Cancelling (`q`, `Ctrl-C`, or EOF) leaves `config.json` untouched.

To configure manually instead, copy [`config.example.json`](config.example.json) to `~/Library/Application Support/QuotaWidget/config.json` and edit it with your local paths. Never commit a personal `config.json` or credentials into the repository.

## Providers

### Codex (`codex`)

Reads rate limits via `codex app-server`. Optional config field:

- `binary`: Custom path to the `codex` binary (auto-detected if omitted).

### Gemini (`gemini`)

Reads quota via `agy usage --json`. Optional config fields:

- `binary`: Custom path to `agy` (auto-detected if omitted).
- `group`: Usage group name (defaults to `"Gemini Models"`).

### Claude (`claude`)

Reads usage from Anthropic's OAuth usage endpoint using your existing local Claude Code sign-in. Credentials are resolved locally at refresh time in this order:

1. `token_env` (optional environment variable **name**, e.g. `"CLAUDE_OAUTH_TOKEN"`, never the raw token)
2. `credentials_file` (defaults to `~/.claude/.credentials.json`)
3. `keychain_service` (defaults to macOS Keychain service `"Claude Code-credentials"`)

Set `credentials_file` or `keychain_service` to `""` to skip that lookup source.

### Arbitrary Services (`command`)

Use `"provider": "command"` for any service that can output JSON from a local command (executed directly as an argv list without a shell):

```json
{
  "name": "My Service",
  "provider": "command",
  "enabled": true,
  "command": ["/path/to/quota-script", "--json"],
  "timeout": 25
}
```

The command's stdout must be a JSON object mapping window labels to objects with `percent` (remaining, `0`–`100`) or `used_percent` (`0`–`100`), plus an optional `reset` (Unix timestamp, ISO-8601 string, or `null`):

```json
{
  "5 hours": {"percent": 82, "reset": "2026-01-01T05:00:00Z"},
  "Week": {"percent": 64, "reset": 1767657600}
}
```

Wrapping under `{"rows": { ... }}` is also supported.

### Extending Built-in Providers

Add a fetcher function `my_provider(config=None) -> dict` in [`refresh.py`](refresh.py) returning `{label: window(percent, reset)}` and register it in `PROVIDERS`:

```python
PROVIDERS["myprovider"] = lambda cfg=None: my_provider(cfg)
```

`setup.py` automatically discovers all keys registered in `refresh.PROVIDERS`.

## Verification

Run the unit tests:

```bash
python3 -m unittest -v
```

Verify the Swift app + widget build and codesign without touching your installed app:

```bash
python3 install.py --build-only
```
