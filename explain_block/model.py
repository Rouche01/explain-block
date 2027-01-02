"""Model backend: `pi -p` when available, else an OpenAI-compatible HTTP call.

Settings come from flags > environment > `~/.config/explain-block/config.json` >
defaults. The prompt contract (`prompt.md` as system prompt + the assembled user
message) is identical for every backend.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompt.md"

TIMEOUT_S = 90
MODEL_PROVIDER = "openrouter"
MODEL_ID = "deepseek/deepseek-v4.1-flash-1214"

DEFAULT_BASE_URLS = {
    "openrouter": "https://openrouter.ai/api/v1",
    "openai": "https://api.openai.com/v1",
    "ollama": "http://localhost:11434/v1",
}
# Provider-specific API key variables, used when EXPLAIN_BLOCK_API_KEY is unset.
PROVIDER_KEY_ENVS = {
    "openrouter": "OPENROUTER_API_KEY",
    "openai": "OPENAI_API_KEY",
}

ENV_KEYS = {
    "backend": "EXPLAIN_BLOCK_BACKEND",
    "provider": "EXPLAIN_BLOCK_PROVIDER",
    "model": "EXPLAIN_BLOCK_MODEL",
    "base_url": "EXPLAIN_BLOCK_BASE_URL",
    "api_key": "EXPLAIN_BLOCK_API_KEY",
    "command": "EXPLAIN_BLOCK_COMMAND",
}
SETTING_KEYS = ("backend", "provider", "model", "base_url", "api_key", "command")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")

# pi 1.11.0 needs Node >= 22 (it imports `enableCompileCache` from node:module). Zed tasks
# run in a login shell where nvm may resolve `node` to an older version (v20 on this
# machine), so the script picks a suitable node for the pi subprocess itself.
MIN_NODE = (22, 0, 0)


@dataclass(frozen=True)
class Settings:
    backend: str | None = None  # auto | pi | http
    provider: str | None = None
    model: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    api_key_env: str | None = None  # env var the config points at for the key
    command: str | None = None  # pi executable override


def _node_version(node_path: str):
    try:
        out = subprocess.run(
            [node_path, "--version"], capture_output=True, text=True, timeout=5
        ).stdout
    except Exception:
        return None
    m = re.match(r"v?(\d+)\.(\d+)\.(\d+)", out.strip())
    return tuple(int(x) for x in m.groups()) if m else None


def find_node() -> str | None:
    """Highest Node >= MIN_NODE we can find on this machine, or None."""
    candidates = {}
    nvm_root = Path(os.environ.get("NVM_DIR", str(Path.home() / ".nvm"))) / "versions" / "node"
    if nvm_root.is_dir():
        for d in nvm_root.iterdir():
            m = re.match(r"v?(\d+)\.(\d+)\.(\d+)", d.name)
            node = d / "bin" / "node"
            if m and node.is_file() and os.access(node, os.X_OK):
                candidates[tuple(int(x) for x in m.groups())] = str(node)
    for p in (
        Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share")))
        / "pi-node"
        / "current"
        / "bin"
        / "node",
        Path("/opt/homebrew/bin/node"),
        Path("/usr/local/bin/node"),
        Path(shutil.which("node") or "/nonexistent"),
    ):
        if p.is_file() and os.access(p, os.X_OK):
            v = _node_version(str(p))
            if v:
                candidates.setdefault(v, str(p))
    ok = [(v, p) for v, p in candidates.items() if v >= MIN_NODE]
    return max(ok)[1] if ok else None


def resolve_pi() -> str | None:
    for p in (
        shutil.which("pi"),
        str(Path.home() / ".local/bin/pi"),
        str(Path.home() / ".pi/agent/bin/pi"),
    ):
        if p and os.access(p, os.X_OK):
            return p
    return None


def config_path(environ=None) -> Path:
    env = os.environ if environ is None else environ
    override = env.get("EXPLAIN_BLOCK_CONFIG")
    if override:
        return Path(override).expanduser()
    base = Path(env.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / "explain-block" / "config.json"


def resolve_settings(overrides=None, environ=None, config_file=None) -> Settings:
    """Resolve backend settings: CLI flags > env vars > config file > defaults."""
    env = os.environ if environ is None else environ
    overrides = overrides or {}
    path = Path(config_file).expanduser() if config_file else config_path(env)

    file_cfg = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8") or "{}")
            if isinstance(loaded, dict):
                file_cfg = loaded
        except (OSError, json.JSONDecodeError) as exc:
            print(f"ignoring invalid config {path}: {exc}")

    values = {k: file_cfg[k] for k in SETTING_KEYS if file_cfg.get(k)}

    # api_key may be named indirectly ("api_key_env": "MY_VAR") in the config file.
    key_env_name = file_cfg.get("api_key_env") or env.get("EXPLAIN_BLOCK_API_KEY_ENV")
    if key_env_name and env.get(key_env_name):
        values["api_key"] = env[key_env_name]

    for key, var in ENV_KEYS.items():
        if env.get(var):
            values[key] = env[var]

    for key in SETTING_KEYS:
        if overrides.get(key):
            values[key] = overrides[key]

    provider = values.get("provider") or MODEL_PROVIDER
    # Only borrow the provider's env key when the provider was chosen explicitly or no
    # custom base_url was given - never send e.g. OPENROUTER_API_KEY to an arbitrary host.
    if not values.get("api_key") and (values.get("provider") or not values.get("base_url")):
        fallback = PROVIDER_KEY_ENVS.get(provider)
        if fallback and env.get(fallback):
            values["api_key"] = env[fallback]

    fields = {k: values.get(k) for k in SETTING_KEYS}
    fields["api_key_env"] = key_env_name or None
    return Settings(**fields)


def _resolved_provider(settings: Settings) -> str:
    return settings.provider or MODEL_PROVIDER


def resolve_model(settings: Settings) -> str | None:
    """The model for this backend; the default model only applies to openrouter."""
    if settings.model:
        return settings.model
    if _resolved_provider(settings) == MODEL_PROVIDER:
        return MODEL_ID
    return None


def resolve_base_url(settings: Settings) -> str | None:
    return settings.base_url or DEFAULT_BASE_URLS.get(_resolved_provider(settings))


def http_config_error(settings: Settings) -> str | None:
    """Why the HTTP backend cannot run with these settings, or None if it can."""
    provider = _resolved_provider(settings)
    base = resolve_base_url(settings)
    if not base:
        return f"no API base URL for provider '{provider}': set EXPLAIN_BLOCK_BASE_URL"
    if not resolve_model(settings):
        return "no model set: set EXPLAIN_BLOCK_MODEL"
    host = (urllib.parse.urlparse(base).hostname or "").lower()
    if not settings.api_key and host not in LOCAL_HOSTS:
        if settings.api_key_env:
            return (
                f"no API key: set ${settings.api_key_env} (or run `explain-block --configure` "
                "and paste a key)"
            )
        return (
            "no API key: set EXPLAIN_BLOCK_API_KEY (or run `explain-block --configure` "
            "and paste a key)"
        )
    return None


def choose_backend(settings: Settings):
    """Return (backend, error): backend is 'pi', 'http', or None with an error message."""
    choice = (settings.backend or "auto").strip().lower()
    if choice == "pi":
        if resolve_pi() is None:
            return None, f"backend 'pi' was requested but pi is not on PATH"
        return "pi", None
    if choice == "http":
        err = http_config_error(settings)
        return (None, err) if err else ("http", None)
    if choice != "auto":
        return None, f"unknown backend '{settings.backend}' (expected auto, pi or http)"

    if resolve_pi() is not None:
        return "pi", None
    err = http_config_error(settings)
    if err is None:
        return "http", None
    return None, (
        "no model backend configured: install pi on PATH, or run "
        "`explain-block --configure` (or set EXPLAIN_BLOCK_BASE_URL / EXPLAIN_BLOCK_MODEL / "
        "EXPLAIN_BLOCK_API_KEY). Detail: " + err
    )


def run_pi(user_message: str, workdir: str, settings: Settings):
    """Run the model through `pi -p`. Returns (answer, seconds) or (None, seconds)."""
    pi_exe = settings.command or resolve_pi()
    missing_msg = f"pi command not found: {pi_exe}" if settings.command else "pi is not on PATH"
    if pi_exe is None:
        print(missing_msg)
        return None, 0.0
    env = os.environ.copy()
    node = find_node()
    if node:
        env["PATH"] = str(Path(node).parent) + os.pathsep + env.get("PATH", "")
    provider = _resolved_provider(settings)
    model = resolve_model(settings)
    argv = [
        pi_exe,
        "-p",
        "--no-session",
        "--no-builtin-tools",
        "--no-context-files",
    ]
    if provider:
        argv += ["--provider", provider]
    if model:
        argv += ["--model", model]
    argv += ["--append-system-prompt", str(PROMPT_PATH), "--", user_message]
    started = time.monotonic()
    try:
        res = subprocess.run(
            argv,
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print(f"timed out after {TIMEOUT_S}s")
        return None, time.monotonic() - started
    except FileNotFoundError:
        print(missing_msg)
        return None, time.monotonic() - started
    if res.returncode != 0:
        err = (res.stderr or "").strip()
        lines = [ln for ln in err.splitlines() if ln.strip()] if err else []
        errors = [ln for ln in lines if "Error" in ln]
        msg = errors[0] if errors else (lines[0] if lines else f"pi exited with {res.returncode}")
        print(f"pi failed: {msg.strip()[:500]}")
        return None, time.monotonic() - started
    out = (res.stdout or "").strip()
    if not out:
        print("no answer")
        return None, time.monotonic() - started
    return out, time.monotonic() - started


def run_http(user_message: str, workdir: str, settings: Settings):
    """Call an OpenAI-compatible `chat/completions` endpoint. Returns (answer, seconds)."""
    base = (resolve_base_url(settings) or "").rstrip("/")
    model = resolve_model(settings)
    system_prompt = PROMPT_PATH.read_text(encoding="utf-8")
    # Accept either an API base URL (.../v1) or the full endpoint (.../v1/chat/completions).
    url = base if base.endswith("/chat/completions") else base + "/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
    }
    headers = {"Content-Type": "application/json", "User-Agent": "explain-block"}
    if settings.api_key:
        headers["Authorization"] = f"Bearer {settings.api_key}"
    data = json.dumps(payload).encode("utf-8")
    started = time.monotonic()
    try:
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as res:
            body = res.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace").strip()
        except Exception:
            pass
        print(f"model request failed (HTTP {exc.code}): {(detail or str(exc))[:500]}")
        return None, time.monotonic() - started
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, TimeoutError):
            print(f"timed out after {TIMEOUT_S}s")
        else:
            print(f"model request failed: {reason}")
        return None, time.monotonic() - started
    except TimeoutError:
        print(f"timed out after {TIMEOUT_S}s")
        return None, time.monotonic() - started
    except OSError as exc:
        print(f"model request failed: {exc}")
        return None, time.monotonic() - started
    try:
        parsed = json.loads(body)
        out = (parsed["choices"][0]["message"]["content"] or "").strip()
    except (ValueError, KeyError, IndexError, TypeError):
        print(f"unexpected model response: {body.strip()[:300]}")
        return None, time.monotonic() - started
    if not out:
        print("no answer")
        return None, time.monotonic() - started
    return out, time.monotonic() - started


def run_model(user_message: str, workdir: str, overrides=None):
    """Ask the configured backend. Returns (answer, seconds) or (None, seconds)."""
    settings = resolve_settings(overrides)
    backend, err = choose_backend(settings)
    if backend is None:
        print(err)
        return None, 0.0
    if backend == "pi":
        return run_pi(user_message, workdir, settings)
    return run_http(user_message, workdir, settings)
