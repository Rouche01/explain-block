import io
import json
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from explain_block import model
from explain_block.model import (
    MODEL_ID,
    Settings,
    choose_backend,
    http_config_error,
    resolve_base_url,
    resolve_model,
    resolve_settings,
    run_http,
    run_model,
    run_pi,
)


def _write_config(tmpdir, data) -> str:
    path = Path(tmpdir) / "config.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


class ResolveSettingsTests(unittest.TestCase):
    def test_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = resolve_settings({}, environ={}, config_file=str(Path(tmp) / "none.json"))
        self.assertIsNone(s.provider)  # provider defaults at resolve time
        self.assertEqual(resolve_model(s), MODEL_ID)
        self.assertIsNone(s.api_key)
        self.assertIsNone(s.backend)

    def test_flags_over_env_over_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write_config(tmp, {
                "model": "file-model",
                "provider": "openrouter",
                "base_url": "https://file.example/v1",
                "api_key": "file-key",
            })
            env = {"EXPLAIN_BLOCK_MODEL": "env-model", "EXPLAIN_BLOCK_API_KEY": "env-key"}
            s = resolve_settings({"model": "flag-model"}, environ=env, config_file=path)
        self.assertEqual(s.model, "flag-model")
        self.assertEqual(s.provider, "openrouter")
        self.assertEqual(s.base_url, "https://file.example/v1")
        self.assertEqual(s.api_key, "env-key")

    def test_api_key_env_indirection_and_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write_config(tmp, {"api_key_env": "MY_SECRET_KEY"})
            s = resolve_settings({}, environ={"MY_SECRET_KEY": "from-named-var"}, config_file=path)
            self.assertEqual(s.api_key, "from-named-var")
            s2 = resolve_settings(
                {},
                environ={"MY_SECRET_KEY": "from-named-var", "EXPLAIN_BLOCK_API_KEY": "direct"},
                config_file=path,
            )
            self.assertEqual(s2.api_key, "direct")

    def test_provider_specific_key_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            none = str(Path(tmp) / "none.json")
            s = resolve_settings({}, environ={"OPENROUTER_API_KEY": "or-key"}, config_file=none)
            self.assertEqual(s.api_key, "or-key")
            s2 = resolve_settings(
                {"provider": "openai"},
                environ={"OPENAI_API_KEY": "oa-key"},
                config_file=none,
            )
            self.assertEqual(s2.api_key, "oa-key")

    def test_custom_base_url_does_not_inherit_provider_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write_config(tmp, {"base_url": "http://localhost:8000/v1", "model": "m"})
            env = {"OPENROUTER_API_KEY": "or-key"}
            anonymous = resolve_settings({}, environ=env, config_file=path)
            explicit = resolve_settings({"provider": "openrouter"}, environ=env, config_file=path)
        self.assertIsNone(anonymous.api_key)  # unchecked key must not leak to a custom host
        self.assertEqual(explicit.api_key, "or-key")

    def test_invalid_config_is_ignored_with_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.json"
            path.write_text("{not json", encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                s = resolve_settings({}, environ={}, config_file=str(path))
        self.assertIsNone(s.provider)
        self.assertIn("ignoring invalid config", buf.getvalue())

    def test_config_env_override_path_and_xdg(self):
        # EXPLAIN_BLOCK_CONFIG beats the XDG default
        with tempfile.TemporaryDirectory() as tmp:
            path = _write_config(tmp, {"model": "custom"})
            env = {"EXPLAIN_BLOCK_CONFIG": path, "XDG_CONFIG_HOME": tmp}
            s = resolve_settings({}, environ=env)
        self.assertEqual(s.model, "custom")
        # without the override, XDG_CONFIG_HOME decides the config location
        self.assertEqual(
            model.config_path({"XDG_CONFIG_HOME": "/custom/xdg"}),
            Path("/custom/xdg/explain-block/config.json"),
        )


class BackendRulesTests(unittest.TestCase):
    def test_openrouter_defaults(self):
        s = Settings()
        self.assertEqual(resolve_base_url(s), "https://openrouter.ai/api/v1")
        self.assertEqual(resolve_model(s), MODEL_ID)

    def test_other_provider_needs_explicit_model(self):
        s = Settings(provider="openai", api_key="k")
        self.assertIsNone(resolve_model(s))
        self.assertIn("EXPLAIN_BLOCK_MODEL", http_config_error(s))

    def test_api_key_required_except_for_localhost(self):
        remote = Settings(model="m", base_url="https://api.example/v1")
        self.assertIn("API key", http_config_error(remote))
        local = Settings(model="m", base_url="http://localhost:11434/v1")
        self.assertIsNone(http_config_error(local))

    def test_missing_key_error_names_the_config_env_var(self):
        s = Settings(provider="openrouter", api_key_env="OPENROUTER_API_KEY")
        self.assertIn("$OPENROUTER_API_KEY", http_config_error(s))

    def test_api_key_env_is_recorded_in_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _write_config(tmp, {"api_key_env": "MY_KEY"})
            s = resolve_settings({}, environ={}, config_file=path)
        self.assertEqual(s.api_key_env, "MY_KEY")

    def test_ollama_defaults_to_localhost(self):
        s = Settings(provider="ollama", model="llama3")
        self.assertEqual(resolve_base_url(s), "http://localhost:11434/v1")
        self.assertIsNone(http_config_error(s))

    def test_unknown_provider_without_base_url(self):
        s = Settings(provider="mystery", model="m", api_key="k")
        self.assertIn("EXPLAIN_BLOCK_BASE_URL", http_config_error(s))


class ChooseBackendTests(unittest.TestCase):
    def test_auto_prefers_pi_when_present(self):
        with mock.patch.object(model, "resolve_pi", return_value="/usr/bin/pi"):
            self.assertEqual(choose_backend(Settings()), ("pi", None))

    def test_auto_falls_back_to_http(self):
        s = Settings(model="m", base_url="https://api.example/v1", api_key="k")
        with mock.patch.object(model, "resolve_pi", return_value=None):
            self.assertEqual(choose_backend(s), ("http", None))

    def test_auto_with_nothing_configured_explains(self):
        with mock.patch.object(model, "resolve_pi", return_value=None):
            backend, err = choose_backend(Settings())
        self.assertIsNone(backend)
        self.assertIn("install pi", err)
        self.assertIn("EXPLAIN_BLOCK_BASE_URL", err)

    def test_explicit_pi_when_missing(self):
        with mock.patch.object(model, "resolve_pi", return_value=None):
            backend, err = choose_backend(Settings(backend="pi"))
        self.assertIsNone(backend)
        self.assertIn("pi is not on PATH", err)

    def test_explicit_http_when_unconfigured(self):
        backend, err = choose_backend(Settings(backend="http"))
        self.assertIsNone(backend)
        self.assertIn("API key", err)

    def test_unknown_backend(self):
        backend, err = choose_backend(Settings(backend="gopher"))
        self.assertIsNone(backend)
        self.assertIn("unknown backend", err)


class RunPiTests(unittest.TestCase):
    def test_argv_uses_settings_and_system_prompt(self):
        captured = {}

        def fake_run(argv, **kwargs):
            captured["argv"] = argv
            return subprocess.CompletedProcess(argv, 0, stdout=" answer \n", stderr="")

        settings = Settings(provider="openai", model="gpt-x", command="/usr/bin/pi")
        with mock.patch.object(model, "find_node", return_value=None), mock.patch.object(
            model.subprocess, "run", side_effect=fake_run
        ):
            out, _ = run_pi("the question", "/tmp", settings)
        self.assertEqual(out, "answer")
        argv = captured["argv"]
        self.assertEqual(argv[0], "/usr/bin/pi")
        self.assertIn("--provider", argv)
        self.assertEqual(argv[argv.index("--provider") + 1], "openai")
        self.assertEqual(argv[argv.index("--model") + 1], "gpt-x")
        self.assertEqual(argv[argv.index("--append-system-prompt") + 1], str(model.PROMPT_PATH))
        self.assertEqual(argv[-1], "the question")

    def test_timeout_message(self):
        def boom(*a, **k):
            raise subprocess.TimeoutExpired(cmd="pi", timeout=1)

        buf = io.StringIO()
        with mock.patch.object(model, "find_node", return_value=None), mock.patch.object(
            model.subprocess, "run", side_effect=boom
        ), redirect_stdout(buf):
            out, _ = run_pi("q", "/tmp", Settings(command="/usr/bin/pi"))
        self.assertIsNone(out)
        self.assertIn("timed out", buf.getvalue())

    def test_missing_command_is_named_in_the_error(self):
        buf = io.StringIO()
        with mock.patch.object(model, "find_node", return_value=None), mock.patch.object(
            model.subprocess, "run", side_effect=FileNotFoundError()
        ), redirect_stdout(buf):
            out, _ = run_pi("q", "/tmp", Settings(command="/no/such/pi"))
        self.assertIsNone(out)
        self.assertIn("/no/such/pi", buf.getvalue())


class _FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class RunHttpTests(unittest.TestCase):
    def test_posts_openai_compatible_payload(self):
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["req"] = req
            captured["timeout"] = timeout
            body = {"choices": [{"message": {"content": "  the answer  "}}]}
            return _FakeResponse(json.dumps(body).encode("utf-8"))

        settings = Settings(model="m1", base_url="https://api.example/v1", api_key="sekret")
        with mock.patch.object(model.urllib.request, "urlopen", side_effect=fake_urlopen):
            out, _ = run_http("explain this", ".", settings)
        self.assertEqual(out, "the answer")
        req = captured["req"]
        self.assertEqual(req.full_url, "https://api.example/v1/chat/completions")
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(captured["timeout"], 90)
        self.assertEqual(req.headers["Authorization"], "Bearer sekret")
        payload = json.loads(req.data.decode("utf-8"))
        self.assertEqual(payload["model"], "m1")
        self.assertEqual(payload["messages"][0]["role"], "system")
        self.assertEqual(
            payload["messages"][0]["content"],
            model.PROMPT_PATH.read_text(encoding="utf-8"),
        )
        self.assertEqual(payload["messages"][1], {"role": "user", "content": "explain this"})

    def test_full_endpoint_url_is_not_doubled(self):
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["req"] = req
            return _FakeResponse(b'{"choices":[{"message":{"content":"ok"}}]}')

        settings = Settings(
            model="m", base_url="http://localhost:1/v1/chat/completions"
        )
        with mock.patch.object(model.urllib.request, "urlopen", side_effect=fake_urlopen):
            out, _ = run_http("q", ".", settings)
        self.assertEqual(out, "ok")
        self.assertEqual(captured["req"].full_url, "http://localhost:1/v1/chat/completions")

    def test_no_authorization_header_without_key(self):
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["req"] = req
            return _FakeResponse(b'{"choices":[{"message":{"content":"ok"}}]}')

        settings = Settings(model="m", base_url="http://localhost:11434/v1")
        with mock.patch.object(model.urllib.request, "urlopen", side_effect=fake_urlopen):
            out, _ = run_http("q", ".", settings)
        self.assertEqual(out, "ok")
        self.assertNotIn("Authorization", captured["req"].headers)

    def test_http_error_reports_detail(self):
        err = urllib.error.HTTPError(
            "https://api.example/v1/chat/completions",
            401,
            "Unauthorized",
            hdrs=None,
            fp=io.BytesIO(b'{"error":"bad key"}'),
        )
        buf = io.StringIO()
        with mock.patch.object(model.urllib.request, "urlopen", side_effect=err), redirect_stdout(buf):
            out, _ = run_http("q", ".", Settings(model="m", base_url="https://api.example/v1", api_key="k"))
        self.assertIsNone(out)
        self.assertIn("401", buf.getvalue())
        self.assertIn("bad key", buf.getvalue())
        err.close()

    def test_timeout_is_reported(self):
        buf = io.StringIO()
        with mock.patch.object(
            model.urllib.request, "urlopen", side_effect=urllib.error.URLError(TimeoutError())
        ), redirect_stdout(buf):
            out, _ = run_http("q", ".", Settings(model="m", base_url="http://localhost:1/v1"))
        self.assertIsNone(out)
        self.assertIn("timed out after 90s", buf.getvalue())

    def test_unexpected_response_body(self):
        buf = io.StringIO()
        with mock.patch.object(
            model.urllib.request, "urlopen", side_effect=lambda *a, **k: _FakeResponse(b"<html>oops</html>")
        ), redirect_stdout(buf):
            out, _ = run_http("q", ".", Settings(model="m", base_url="http://localhost:1/v1"))
        self.assertIsNone(out)
        self.assertIn("unexpected model response", buf.getvalue())


class RunModelDispatchTests(unittest.TestCase):
    def test_uses_pi_when_selected(self):
        with mock.patch.object(model, "resolve_settings", return_value=Settings()), mock.patch.object(
            model, "resolve_pi", return_value="/usr/bin/pi"
        ), mock.patch.object(model, "run_pi", return_value=("pi answer", 1.0)) as rp, mock.patch.object(
            model, "run_http"
        ) as rh:
            out, _ = run_model("q", ".")
        self.assertEqual(out, "pi answer")
        rp.assert_called_once()
        rh.assert_not_called()

    def test_uses_http_when_pi_missing_and_configured(self):
        s = Settings(model="m", base_url="https://api.example/v1", api_key="k")
        with mock.patch.object(model, "resolve_settings", return_value=s), mock.patch.object(
            model, "resolve_pi", return_value=None
        ), mock.patch.object(model, "run_http", return_value=("http answer", 1.0)) as rh:
            out, _ = run_model("q", ".")
        self.assertEqual(out, "http answer")
        rh.assert_called_once()

    def test_nothing_configured_prints_actionable_error(self):
        buf = io.StringIO()
        with mock.patch.object(model, "resolve_settings", return_value=Settings()), mock.patch.object(
            model, "resolve_pi", return_value=None
        ), redirect_stdout(buf):
            out, elapsed = run_model("q", ".")
        self.assertIsNone(out)
        self.assertEqual(elapsed, 0.0)
        self.assertIn("no model backend configured", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
