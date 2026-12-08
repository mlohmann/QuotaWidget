"""Interactive, repeatable service setup walkthrough for QuotaWidget."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import tempfile

import refresh

ENV_VAR_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

BUILTIN_ORDER = ("codex", "gemini", "claude")
BUILTIN_DEFAULTS = {
    "codex": {"name": "Codex", "provider": "codex"},
    "gemini": {"name": "Gemini", "provider": "gemini", "group": "Gemini Models"},
    "claude": {"name": "Claude", "provider": "claude"},
}


def default_detect(provider):
    if provider == "codex":
        return bool(shutil.which("codex") or Path(refresh.CODEX).is_file())
    if provider == "gemini":
        return bool(shutil.which("agy") or Path(refresh.AGY).is_file())
    if provider == "claude":
        return refresh.CLAUDE_CREDENTIALS.is_file()
    return False


def save_config(path, config):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    fd, tmp_name = tempfile.mkstemp(prefix=".config.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(config, handle, indent=2)
            handle.write("\n")
        tmp_path.replace(path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def load_existing_config(path):
    path = Path(path)
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("services"), list):
        raise ValueError(f"Invalid config format in {path}: expected a JSON object with a 'services' list")
    return data


def ask(prompt, default=None, input_fn=input):
    suffix = f" [{default}]" if default not in (None, "") else ""
    reply = input_fn(f"{prompt}{suffix}: ").strip()
    return reply if reply else (default or "")


def ask_bool(prompt, default=True, input_fn=input):
    hint = "Y/n" if default else "y/N"
    while True:
        reply = input_fn(f"{prompt} [{hint}]: ").strip().lower()
        if not reply:
            return default
        if reply in ("y", "yes"):
            return True
        if reply in ("n", "no"):
            return False


def ask_optional_override(prompt, current, default_hint, input_fn=input):
    hint = current if current is not None else default_hint
    reply = input_fn(f"{prompt} [{hint}, '-' to reset]: ").strip()
    if not reply:
        return current
    if reply == "-":
        return None
    return reply


def configure_service_fields(provider, existing=None, existing_names=(), input_fn=input, output_fn=print):
    entry = dict(existing) if existing else {}
    entry["provider"] = provider
    default_name = entry.get("name") or BUILTIN_DEFAULTS.get(provider, {}).get("name", "")
    while True:
        name = ask("Display name", default_name, input_fn=input_fn).strip()
        if not name:
            output_fn("Display name cannot be empty.")
            continue
        if name in existing_names and name != entry.get("name"):
            output_fn(f"A service named '{name}' already exists. Choose a different name.")
            continue
        entry["name"] = name
        break

    entry["enabled"] = bool(entry.get("enabled", True))

    if provider == "codex":
        binary = ask_optional_override("Codex CLI path", entry.get("binary"), "auto-detect", input_fn=input_fn)
        if binary:
            entry["binary"] = binary
        else:
            entry.pop("binary", None)
    elif provider == "gemini":
        binary = ask_optional_override("Gemini/agy CLI path", entry.get("binary"), "auto-detect", input_fn=input_fn)
        if binary:
            entry["binary"] = binary
        else:
            entry.pop("binary", None)
        group = ask("Usage group name", entry.get("group") or "Gemini Models", input_fn=input_fn)
        if group and group != "Gemini Models":
            entry["group"] = group
        elif "group" in entry and group == "Gemini Models":
            entry["group"] = "Gemini Models"
    elif provider == "claude":
        output_fn("Claude credentials are read locally at refresh time and never saved in config.json.")
        while True:
            env_name = ask_optional_override(
                "Optional OAuth token env var name (not the token itself)",
                entry.get("token_env"),
                "none",
                input_fn=input_fn,
            )
            if not env_name:
                entry.pop("token_env", None)
                break
            if ENV_VAR_RE.match(env_name):
                entry["token_env"] = env_name
                break
            output_fn("Enter a valid environment variable name (e.g. CLAUDE_OAUTH_TOKEN), not a raw secret.")
        cred_file = ask_optional_override(
            "Local credentials file path",
            entry.get("credentials_file"),
            "~/.claude/.credentials.json",
            input_fn=input_fn,
        )
        if cred_file is not None:
            entry["credentials_file"] = cred_file
        else:
            entry.pop("credentials_file", None)
        keychain = ask_optional_override(
            "macOS Keychain service name",
            entry.get("keychain_service"),
            refresh.CLAUDE_KEYCHAIN,
            input_fn=input_fn,
        )
        if keychain is not None:
            entry["keychain_service"] = keychain
        else:
            entry.pop("keychain_service", None)
    elif provider == "command":
        current_cmd = shlex.join(entry["command"]) if isinstance(entry.get("command"), list) else ""
        while True:
            raw = ask("Command to run (must print JSON quota rows)", current_cmd, input_fn=input_fn)
            try:
                argv = shlex.split(raw)
            except ValueError as exc:
                output_fn(f"Could not parse command: {exc}")
                continue
            if not argv:
                output_fn("Command cannot be empty.")
                continue
            entry["command"] = argv
            break
        raw_timeout = ask("Timeout in seconds (1-120)", str(entry.get("timeout", 25)), input_fn=input_fn)
        try:
            timeout = int(raw_timeout)
            if not 1 <= timeout <= 120:
                raise ValueError()
        except ValueError:
            timeout = entry.get("timeout", 25)
        if timeout != 25 or "timeout" in entry:
            entry["timeout"] = timeout
    return entry


def summarize_services(services, output_fn=print):
    if not services:
        output_fn("No services configured yet.")
        return
    output_fn("\nConfigured services:")
    for idx, svc in enumerate(services, 1):
        status = "enabled" if svc.get("enabled", True) else "disabled"
        output_fn(f"  {idx}. {svc.get('name', '?')} ({svc.get('provider', '?')}) [{status}]")


def walkthrough_builtins(services, detect_fn, input_fn, output_fn):
    for provider in BUILTIN_ORDER:
        match_index = next((i for i, s in enumerate(services) if s.get("provider") == provider), None)
        existing = services[match_index] if match_index is not None else None
        detected = detect_fn(provider)
        label = BUILTIN_DEFAULTS[provider]["name"]
        note = "detected locally" if detected else "not detected locally"
        if existing is not None:
            current_enabled = bool(existing.get("enabled", True))
            enable = ask_bool(
                f"Keep {existing.get('name', label)} ({provider}, {note}) enabled?",
                default=current_enabled,
                input_fn=input_fn,
            )
            existing["enabled"] = enable
            if enable and ask_bool(f"Edit settings for {existing.get('name', label)}?", default=False, input_fn=input_fn):
                other_names = {s.get("name") for i, s in enumerate(services) if i != match_index}
                services[match_index] = configure_service_fields(
                    provider, existing=existing, existing_names=other_names, input_fn=input_fn, output_fn=output_fn
                )
        else:
            if ask_bool(f"Enable {label} ({note})?", default=detected, input_fn=input_fn):
                other_names = {s.get("name") for s in services}
                services.append(
                    configure_service_fields(provider, existing_names=other_names, input_fn=input_fn, output_fn=output_fn)
                )


def prompt_add_service(services, input_fn, output_fn):
    choices = list(refresh.PROVIDERS.keys())
    output_fn(f"\nAvailable providers: {', '.join(choices)}")
    while True:
        provider = ask("Provider type", "command", input_fn=input_fn).lower()
        if provider in refresh.PROVIDERS:
            break
        output_fn(f"Unknown provider '{provider}'. Choose one of: {', '.join(choices)}")
    other_names = {s.get("name") for s in services}
    services.append(
        configure_service_fields(provider, existing_names=other_names, input_fn=input_fn, output_fn=output_fn)
    )


def prompt_manage_existing(services, input_fn, output_fn):
    if not services:
        output_fn("No existing services to edit.")
        return
    summarize_services(services, output_fn=output_fn)
    choice = ask("Select service number (blank to cancel)", "", input_fn=input_fn)
    if not choice:
        return
    try:
        idx = int(choice) - 1
        if not 0 <= idx < len(services):
            raise ValueError()
    except ValueError:
        output_fn("Invalid selection.")
        return
    svc = services[idx]
    action = ask("Action: [e]dit, [t]oggle enable, [r]emove, [c]ancel", "e", input_fn=input_fn).lower()
    if action in ("t", "toggle"):
        svc["enabled"] = not svc.get("enabled", True)
        state = "enabled" if svc["enabled"] else "disabled"
        output_fn(f"{svc['name']} is now {state}.")
    elif action in ("r", "remove"):
        removed = services.pop(idx)
        output_fn(f"Removed {removed.get('name', '?')}.")
    elif action in ("e", "edit"):
        other_names = {s.get("name") for i, s in enumerate(services) if i != idx}
        services[idx] = configure_service_fields(
            svc.get("provider", "command"),
            existing=svc,
            existing_names=other_names,
            input_fn=input_fn,
            output_fn=output_fn,
        )


def run_setup(config_path=None, input_fn=input, output_fn=print, detect_fn=default_detect):
    path = Path(config_path) if config_path else refresh.CACHE / "config.json"
    existing = load_existing_config(path)
    is_rerun = existing is not None
    config = dict(existing) if is_rerun else {"services": []}
    services = [dict(s) for s in config.get("services", []) if isinstance(s, dict)]

    output_fn("QuotaWidget Service Setup")
    output_fn(f"Config path: {path}")

    try:
        if not is_rerun:
            output_fn("\nWalk through built-in providers (press Enter to accept defaults):")
            walkthrough_builtins(services, detect_fn=detect_fn, input_fn=input_fn, output_fn=output_fn)
            while ask_bool("\nAdd another or custom service?", default=False, input_fn=input_fn):
                prompt_add_service(services, input_fn=input_fn, output_fn=output_fn)
        else:
            output_fn("\nExisting configuration found. Unchanged settings will be preserved.")
            while True:
                summarize_services(services, output_fn=output_fn)
                output_fn("\nOptions: [1] Built-in providers  [2] Add service  [3] Edit/toggle/remove  [4] Save & finish  [q] Quit")
                choice = ask("Choose an option", "4", input_fn=input_fn).lower()
                if choice in ("4", "save", "done"):
                    break
                if choice in ("q", "quit"):
                    output_fn("Exited without changing config.")
                    return None
                if choice == "1":
                    walkthrough_builtins(services, detect_fn=detect_fn, input_fn=input_fn, output_fn=output_fn)
                elif choice == "2":
                    prompt_add_service(services, input_fn=input_fn, output_fn=output_fn)
                elif choice == "3":
                    prompt_manage_existing(services, input_fn=input_fn, output_fn=output_fn)
                else:
                    output_fn("Enter 1, 2, 3, 4, or q.")
    except (EOFError, KeyboardInterrupt):
        output_fn("\nSetup cancelled; existing configuration was not modified.")
        return None

    config["services"] = services
    save_config(path, config)
    summarize_services(services, output_fn=output_fn)
    output_fn(f"\nSaved configuration to {path}")
    return config


def main(argv=None):
    parser = argparse.ArgumentParser(description="Configure QuotaWidget services interactively.")
    parser.add_argument("--config", help="Path to config.json (defaults to ~/Library/Application Support/QuotaWidget/config.json)")
    args = parser.parse_args(argv)
    result = run_setup(config_path=args.config)
    return 0 if result is not None else 1


if __name__ == "__main__":
    sys.exit(main())
