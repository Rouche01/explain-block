"""Interactive model-backend setup (`explain-block --configure`) and `--show-config`."""
from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

from .model import (
    MODEL_ID,
    MODEL_PROVIDER,
    choose_backend,
    config_path,
    resolve_base_url,
    resolve_model,
)

OLLAMA_TAGS_URL = "http://localhost:11434/api/tags"


def discover_ollama_models(timeout: float = 2.0):
    """Model names reported by a local Ollama daemon (embedding models filtered out)."""
    try:
        with urllib.request.urlopen(OLLAMA_TAGS_URL, timeout=timeout) as res:
            data = json.loads(res.read().decode("utf-8", errors="replace"))
        names = [
            m.get("name")
            for m in data.get("models", [])
            if isinstance(m, dict) and m.get("name")
        ]
        return [n for n in names if "embed" not in n]
    except Exception:
        return []


def write_config(path: Path, cfg: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    # The file may hold an API key: keep it private to the user.
    os.chmod(path, 0o600)


def run_wizard(ask=input, say=print, path: Path | None = None, ollama_models=None,
               environ=None) -> int:
    """Ask a few questions and write the model backend config file."""
    env = os.environ if environ is None else environ
    target = path or config_path(env)

    say("explain-block — model backend setup")
    say("")
    say("  1) Ollama (local, http://localhost:11434/v1)")
    say("  2) OpenRouter (cloud, https://openrouter.ai/api/v1)")
    say("  3) OpenAI (cloud, https://api.openai.com/v1)")
    say("  4) Other OpenAI-compatible endpoint")
    say("  5) Pi (already installed; nothing to configure)")
    say("")

    choice = ""
    while choice not in {"1", "2", "3", "4", "5"}:
        choice = ask("Choose a backend [1-5]: ").strip()
        if choice not in {"1", "2", "3", "4", "5"}:
            say("Please enter a number from 1 to 5.")
    if choice == "5":
        say("Pi is used automatically when `pi` is on PATH; no config file is needed.")
        return 0

    cfg: dict = {"backend": "http"}
    if choice == "1":
        cfg["provider"] = "ollama"
        models = ollama_models if ollama_models is not None else discover_ollama_models()
        if models:
            say(f"Models found in Ollama: {', '.join(models[:8])}")
        else:
            say(
                "No Ollama daemon answered at localhost:11434 — enter a model you have "
                "pulled, e.g. `ollama pull qwen2.5-coder:7b`."
            )
        default_model = models[0] if models else "llama3"
        cfg["model"] = ask(f"Model [{default_model}]: ").strip() or default_model
    elif choice in ("2", "3"):
        if choice == "2":
            cfg["provider"] = "openrouter"
            default_model, key_var = MODEL_ID, "OPENROUTER_API_KEY"
            say("Create an API key at https://openrouter.ai/keys")
        else:
            cfg["provider"] = "openai"
            default_model, key_var = "", "OPENAI_API_KEY"
            say("Create an API key at https://platform.openai.com/api-keys")
        model = ""
        while not model:
            prompt = f"Model [{default_model}]: " if default_model else "Model: "
            model = ask(prompt).strip() or default_model
            if not model:
                say("A model name is required for this provider.")
        cfg["model"] = model
        pasted = ask(f"API key (paste it, or leave blank to use env var {key_var}): ").strip()
        if pasted:
            cfg["api_key"] = pasted
        else:
            cfg["api_key_env"] = key_var
            if env.get(key_var):
                say(f"Found ${key_var} in your environment - the config will read it from there.")
            else:
                say(
                    f"${key_var} is not set yet. Add it to your shell profile, for example:\n"
                    f"    echo 'export {key_var}=<your-key>' >> ~/.zshrc\n"
                    "Zed tasks run in a login shell, so that works there too - or re-run "
                    "`explain-block --configure` and paste the key instead."
                )
    else:  # 4: arbitrary OpenAI-compatible endpoint
        base = ""
        while not base.startswith(("http://", "https://")):
            base = ask("Base URL (e.g. http://localhost:8000/v1): ").strip()
            if not base.startswith(("http://", "https://")):
                say("Base URL must start with http:// or https://.")
        cfg["base_url"] = base
        model = ""
        while not model:
            model = ask("Model: ").strip()
            if not model:
                say("A model name is required.")
        cfg["model"] = model
        pasted = ask("API key (optional; paste it, or leave blank to skip): ").strip()
        if pasted:
            cfg["api_key"] = pasted

    say("")
    say(f"Will write {target}:")
    for key, value in cfg.items():
        say(f"  {key}: {'<set>' if key == 'api_key' else value}")
    answer = ask("Write this config? [Y/n]: ").strip().lower()
    if answer in ("n", "no"):
        say("Nothing written.")
        return 0
    write_config(target, cfg)
    say(f"Wrote {target}")
    say("Try it:  explain-block --file path/to/file.rs --row 10 --symbol 'fn name'")
    return 0


def describe_settings(settings, environ=None) -> str:
    """Human-readable summary of the effective model backend settings (key never shown)."""
    env = os.environ if environ is None else environ
    path = config_path(env)
    backend, err = choose_backend(settings)
    if settings.backend and backend:
        backend_line = f"backend: {backend}"
    else:
        backend_line = f"backend: {settings.backend or 'auto'} -> {backend or 'none'}"
    lines = [
        f"config file: {path} ({'found' if path.is_file() else 'not found'})",
        backend_line,
    ]
    if backend is None and err:
        lines.append(f"  problem: {err}")
    elif backend == "pi":
        lines.append(f"  pi: {settings.command or 'found on PATH'}")
    lines += [
        f"provider: {settings.provider or MODEL_PROVIDER}",
        f"model: {resolve_model(settings) or '(not set)'}",
        f"base_url: {resolve_base_url(settings) or '(not set)'}",
    ]
    if settings.api_key:
        lines.append("api_key: set")
    elif settings.api_key_env:
        lines.append(f"api_key: not set (waiting for ${settings.api_key_env})")
    else:
        lines.append("api_key: not set")
    if settings.command:
        lines.append(f"command: {settings.command}")
    return "\n".join(lines)
