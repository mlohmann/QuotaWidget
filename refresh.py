import concurrent.futures
import datetime
import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import time
import urllib.request

HOME = Path.home()
CACHE = HOME / "Library/Application Support/QuotaWidget"
CODEX = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
AGY = str(HOME / ".local/bin/agy")
CLAUDE_CREDENTIALS = HOME / ".claude/.credentials.json"
CLAUDE_KEYCHAIN = "Claude Code-credentials"
CLAUDE_USAGE_URL = "https://api.anthropic.com/api/oauth/usage"

DEFAULT_SERVICES = (
    {"name": "Codex", "provider": "codex", "enabled": True},
    {"name": "Gemini", "provider": "gemini", "enabled": True},
)


def parse_reset(value):
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("Invalid reset timestamp")
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        return datetime.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    raise ValueError("Invalid reset timestamp")


def window(percent, reset):
    if isinstance(percent, bool) or not isinstance(percent, (int, float)) or not 0 <= percent <= 100:
        raise ValueError("Invalid percentage")
    return {"percent": round(percent), "reset": parse_reset(reset)}


def resolve_binary(configured, command_name, fallback):
    if configured:
        expanded = os.path.expanduser(configured)
        return expanded if os.sep in expanded else (shutil.which(expanded) or expanded)
    return shutil.which(command_name) or fallback


def codex_rows(data):
    rows = {}
    for key in ("primary", "secondary"):
        bucket = data.get(key)
        if bucket:
            minutes = bucket["windowDurationMins"]
            label = {300: "5 hours", 10080: "Week"}.get(minutes, f"{minutes} min")
            rows[label] = window(100 - bucket["usedPercent"], bucket.get("resetsAt"))
    return rows


def gemini_rows(data, group_name="Gemini Models"):
    group = next(g for g in data["command"]["data"]["groups"] if g["name"] == group_name)
    rows = {}
    for bucket in group["buckets"]:
        duration = bucket["window"]
        rows[{"5h": "5 hours", "weekly": "Week"}.get(duration, duration)] = window(
            bucket["remaining_fraction"] * 100, bucket.get("reset_time")
        )
    return rows


def claude_rows(data):
    rows = {}
    for key, label in (
        ("five_hour", "5 hours"),
        ("seven_day", "Week"),
        ("seven_day_opus", "Opus"),
        ("seven_day_sonnet", "Sonnet"),
    ):
        bucket = data.get(key)
        if isinstance(bucket, dict) and bucket.get("utilization") is not None:
            rows[label] = window(100 - bucket["utilization"], bucket.get("resets_at"))
    return rows


def command_rows(data):
    if not isinstance(data, dict):
        raise ValueError("Command output must be a JSON object")
    source = data["rows"] if isinstance(data.get("rows"), dict) else data
    rows = {}
    for label, bucket in source.items():
        if not isinstance(label, str) or not label.strip() or not isinstance(bucket, dict):
            continue
        if "percent" in bucket:
            percent = bucket["percent"]
        elif "used_percent" in bucket:
            percent = 100 - bucket["used_percent"]
        else:
            raise ValueError(f"Missing percent for {label}")
        rows[label.strip()] = window(percent, bucket.get("reset"))
    return rows


def extract_token(raw):
    text = raw.strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
    except ValueError:
        return text
    if isinstance(parsed, dict):
        oauth = parsed.get("claudeAiOauth")
        if isinstance(oauth, dict) and oauth.get("accessToken"):
            return str(oauth["accessToken"]).strip()
        for key in ("accessToken", "access_token", "token"):
            if parsed.get(key):
                return str(parsed[key]).strip()
    return None


def claude_token(config=None):
    config = config or {}
    env_name = config.get("token_env")
    if env_name:
        token = os.environ.get(env_name, "").strip()
        if token:
            return token
    cred_file = config.get("credentials_file")
    if cred_file is None:
        cred_file = str(CLAUDE_CREDENTIALS)
    if cred_file:
        cred_path = Path(os.path.expanduser(cred_file))
        if cred_path.is_file():
            try:
                token = extract_token(cred_path.read_text())
                if token:
                    return token
            except OSError:
                pass
    service = config.get("keychain_service")
    if service is None:
        service = CLAUDE_KEYCHAIN
    if service:
        try:
            raw = subprocess.check_output(
                ["security", "find-generic-password", "-s", service, "-w"],
                stderr=subprocess.DEVNULL,
                timeout=10,
                text=True,
            )
            token = extract_token(raw)
            if token:
                return token
        except (OSError, subprocess.SubprocessError):
            pass
    raise RuntimeError("Claude credentials not found")


def codex(config=None):
    config = config or {}
    binary = resolve_binary(config.get("binary"), "codex", CODEX)
    with subprocess.Popen([binary, "app-server"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0) as proc:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)
                buffer = b""
                deadline = time.monotonic() + 25

                def request(message):
                    nonlocal buffer
                    proc.stdin.write(json.dumps(message).encode() + b"\n")
                    while time.monotonic() < deadline:
                        while b"\n" not in buffer:
                            if not selector.select(max(0, deadline - time.monotonic())):
                                raise TimeoutError()
                            chunk = os.read(proc.stdout.fileno(), 65536)
                            if not chunk:
                                raise EOFError()
                            buffer += chunk
                        line, buffer = buffer.split(b"\n", 1)
                        reply = json.loads(line)
                        if reply.get("id") == message["id"]:
                            return reply["result"]
                    raise TimeoutError()

                request({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "quota_widget", "version": "1.0"}}})
                proc.stdin.write(b'{"method":"initialized"}\n')
                return codex_rows(request({"id": 2, "method": "account/rateLimits/read", "params": {}})["rateLimits"])
        finally:
            proc.kill()


def gemini(config=None):
    config = config or {}
    binary = resolve_binary(config.get("binary"), "agy", AGY)
    raw = subprocess.check_output([binary, "usage", "--json"], stderr=subprocess.DEVNULL, timeout=25)
    return gemini_rows(json.loads(raw), group_name=config.get("group") or "Gemini Models")


class NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def claude(config=None):
    config = config or {}
    if config.get("url") and config["url"] != CLAUDE_USAGE_URL:
        raise ValueError("Claude usage URL must match the Anthropic usage endpoint")
    token = claude_token(config)
    req = urllib.request.Request(
        CLAUDE_USAGE_URL,
        headers={
            "Authorization": f"Bearer {token}",
            "anthropic-beta": "oauth-2025-04-20",
            "User-Agent": "claude-code/2.0",
            "Accept": "application/json",
        },
    )
    opener = urllib.request.build_opener(NoRedirects())
    with opener.open(req, timeout=25) as resp:
        return claude_rows(json.loads(resp.read().decode()))


def command(config):
    argv = config.get("command")
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a for a in argv):
        raise ValueError("Command provider requires a non-empty command list")
    cmd = [os.path.expanduser(argv[0]), *argv[1:]]
    timeout = config.get("timeout", 25)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 1 <= timeout <= 120:
        timeout = 25
    raw = subprocess.check_output(cmd, stderr=subprocess.DEVNULL, timeout=timeout)
    return command_rows(json.loads(raw))


# Extensible provider registry: add custom fetchers here as fn(service_config) -> rows dict.
PROVIDERS = {
    "codex": lambda cfg=None: codex(cfg),
    "gemini": lambda cfg=None: gemini(cfg),
    "claude": lambda cfg=None: claude(cfg),
    "command": lambda cfg: command(cfg),
}


def load_config(cache=None):
    path = (cache or CACHE) / "config.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or not isinstance(data.get("services"), list):
        raise ValueError("config.json must contain a 'services' list")
    return data


def configured_services(config):
    if config is None:
        return [dict(item) for item in DEFAULT_SERVICES]
    seen = set()
    services = []
    for entry in config.get("services", []):
        if not isinstance(entry, dict) or not entry.get("enabled", True):
            continue
        name = entry.get("name")
        if not isinstance(name, str) or not name.strip() or name.strip() in seen:
            continue
        clean = dict(entry, name=name.strip())
        seen.add(clean["name"])
        services.append(clean)
    return services


def fetch_service(service):
    provider = service.get("provider")
    fetcher = PROVIDERS.get(provider)
    if fetcher is None:
        raise ValueError(f"Unknown provider: {provider}")
    return fetcher(service)


def main():
    import fcntl
    CACHE.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = CACHE / "quota.json"
    with (CACHE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            state = json.loads(path.read_text())
            if not isinstance(state, dict):
                state = {}
        except (FileNotFoundError, ValueError):
            state = {}
        config = load_config(CACHE)
        services = configured_services(config)
        if config is not None:
            keep = {s["name"] for s in services}
            state = {k: v for k, v in state.items() if k in keep}
        if services:
            with concurrent.futures.ThreadPoolExecutor() as pool:
                jobs = {service["name"]: pool.submit(fetch_service, service) for service in services}
                for name, job in jobs.items():
                    try:
                        rows = job.result()
                        if not rows:
                            raise ValueError()
                        state[name] = {"rows": rows, "updated": time.time(), "failed": False}
                    except Exception:
                        state.setdefault(name, {"rows": {}})["failed"] = True
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state))
        tmp.replace(path)


if __name__ == "__main__":
    main()
