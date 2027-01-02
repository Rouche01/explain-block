import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from explain_block import cli, setup
from explain_block.model import MODEL_ID, Settings
from explain_block.setup import describe_settings, run_wizard, write_config


class _Script:
    """Fake input(): returns scripted answers and records prompts."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.prompts = []

    def __call__(self, prompt=""):
        self.prompts.append(prompt)
        if not self.answers:
            raise AssertionError(f"unexpected question: {prompt!r}")
        return self.answers.pop(0)


class WizardTests(unittest.TestCase):
    def _run(self, answers, ollama_models=None):
        script = _Script(answers)
        said = []
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "cfg" / "config.json"
            rc = run_wizard(
                ask=script,
                say=said.append,
                path=target,
                ollama_models=ollama_models or [],
                environ={},
            )
            data = json.loads(target.read_text()) if target.is_file() else None
            mode = target.stat().st_mode & 0o777 if target.is_file() else None
        self.assertEqual(script.answers, [], "not all scripted answers were used")
        return rc, data, mode, said

    def test_ollama_picks_discovered_model_as_default(self):
        rc, data, mode, said = self._run(["1", "", "y"], ollama_models=["qwen2.5-coder:14b", "qwen2.5:3b"])
        self.assertEqual(rc, 0)
        self.assertEqual(data, {"backend": "http", "provider": "ollama", "model": "qwen2.5-coder:14b"})
        self.assertEqual(mode, 0o600)
        self.assertTrue(any("Models found in Ollama" in s for s in said))

    def test_ollama_accepts_custom_model(self):
        rc, data, _, _ = self._run(["1", "qwen2.5:3b", "y"])
        self.assertEqual(data["model"], "qwen2.5:3b")

    def test_openrouter_blank_key_uses_env_var_and_default_model(self):
        rc, data, _, said = self._run(["2", "", "", "y"])
        self.assertEqual(data, {
            "backend": "http",
            "provider": "openrouter",
            "model": MODEL_ID,
            "api_key_env": "OPENROUTER_API_KEY",
        })
        joined = "\n".join(said)
        self.assertIn("https://openrouter.ai/keys", joined)
        self.assertIn("$OPENROUTER_API_KEY is not set yet", joined)
        self.assertIn("export OPENROUTER_API_KEY=", joined)

    def test_openrouter_sees_existing_env_key(self):
        script = _Script(["2", "", "", "y"])
        said = []
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "config.json"
            run_wizard(
                ask=script, say=said.append, path=target, ollama_models=[],
                environ={"OPENROUTER_API_KEY": "sk-or-existing"},
            )
            data = json.loads(target.read_text())
        self.assertEqual(data["api_key_env"], "OPENROUTER_API_KEY")
        self.assertTrue(any("Found $OPENROUTER_API_KEY" in s for s in said), said)

    def test_openrouter_pasted_key_is_stored_privately(self):
        rc, data, mode, _ = self._run(["2", "", "sk-or-test", "y"])
        self.assertEqual(data["api_key"], "sk-or-test")
        self.assertNotIn("api_key_env", data)
        self.assertEqual(mode, 0o600)

    def test_openai_requires_a_model(self):
        rc, data, _, _ = self._run(["3", "", "gpt-4o-mini", "", "y"])
        self.assertEqual(data["provider"], "openai")
        self.assertEqual(data["model"], "gpt-4o-mini")
        self.assertEqual(data["api_key_env"], "OPENAI_API_KEY")

    def test_other_endpoint_validates_url(self):
        rc, data, _, _ = self._run(
            ["4", "not-a-url", "http://localhost:8000/v1", "", "mymodel", "", "y"]
        )
        self.assertEqual(data, {
            "backend": "http",
            "base_url": "http://localhost:8000/v1",
            "model": "mymodel",
        })

    def test_pi_needs_no_config(self):
        rc, data, _, said = self._run(["5"])
        self.assertEqual(rc, 0)
        self.assertIsNone(data)
        self.assertTrue(any("no config file is needed" in s for s in said))

    def test_declining_write_touches_nothing(self):
        rc, data, _, said = self._run(["1", "", "n"])
        self.assertEqual(rc, 0)
        self.assertIsNone(data)
        self.assertIn("Nothing written.", said)

    def test_invalid_choice_is_retried(self):
        rc, data, _, said = self._run(["9", "1", "", "y"])
        self.assertEqual(data["provider"], "ollama")
        self.assertTrue(any("Please enter a number" in s for s in said))

    def test_ollama_unreachable_gives_a_hint(self):
        rc, data, _, said = self._run(["1", "mymodel", "y"], ollama_models=[])
        self.assertEqual(data["model"], "mymodel")
        self.assertTrue(any("No Ollama daemon" in s for s in said), said)

    def test_preview_masks_the_api_key(self):
        _, _, _, said = self._run(["2", "", "sk-secret", "y"])
        joined = "\n".join(said)
        self.assertNotIn("sk-secret", joined)
        self.assertIn("api_key: <set>", joined)


class WriteConfigTests(unittest.TestCase):
    def test_creates_parent_dirs_and_private_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "a" / "b" / "config.json"
            write_config(target, {"model": "x"})
            self.assertEqual(json.loads(target.read_text()), {"model": "x"})
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)


class DescribeSettingsTests(unittest.TestCase):
    def test_nothing_configured_reports_problem(self):
        with mock.patch("explain_block.model.resolve_pi", return_value=None):
            text = describe_settings(Settings(), environ={})
        self.assertIn("backend: auto -> none", text)
        self.assertIn("no model backend configured", text)
        self.assertIn("api_key: not set", text)

    def test_key_is_never_printed(self):
        s = Settings(model="m", base_url="https://api.example/v1", api_key="hunter2")
        with mock.patch("explain_block.model.resolve_pi", return_value=None):
            text = describe_settings(s, environ={})
        self.assertIn("backend: auto -> http", text)
        self.assertIn("api_key: set", text)
        self.assertNotIn("hunter2", text)

    def test_missing_key_names_the_env_var_from_config(self):
        s = Settings(model="m", provider="openrouter", api_key_env="OPENROUTER_API_KEY")
        with mock.patch("explain_block.model.resolve_pi", return_value=None):
            text = describe_settings(s, environ={})
        self.assertIn("waiting for $OPENROUTER_API_KEY", text)

    def test_pi_backend_shown(self):
        with mock.patch("explain_block.model.resolve_pi", return_value="/usr/bin/pi"):
            text = describe_settings(Settings(), environ={})
        self.assertIn("backend: auto -> pi", text)


class CliDispatchTests(unittest.TestCase):
    def test_configure_flag_runs_wizard_before_any_file_check(self):
        with mock.patch.object(setup, "run_wizard", return_value=0) as rw:
            self.assertEqual(cli.main(["--configure"]), 0)
        rw.assert_called_once()

    def test_configure_cancel_is_reported_not_traced(self):
        for exc in (KeyboardInterrupt(), EOFError()):
            buf = io.StringIO()
            with mock.patch.object(setup, "run_wizard", side_effect=exc), redirect_stdout(buf):
                self.assertEqual(cli.main(["--configure"]), 1)
            self.assertIn("Configuration cancelled.", buf.getvalue())

    def test_show_config_applies_flag_overrides(self):
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"EXPLAIN_BLOCK_CONFIG": "/nonexistent/config.json"}), \
                redirect_stdout(buf):
            self.assertEqual(cli.main(["--show-config", "--model", "flag-model"]), 0)
        self.assertIn("model: flag-model", buf.getvalue())

    def test_show_config_flag_prints_and_exits(self):
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"EXPLAIN_BLOCK_CONFIG": "/nonexistent/config.json"}), \
                redirect_stdout(buf):
            self.assertEqual(cli.main(["--show-config"]), 0)
        out = buf.getvalue()
        self.assertIn("config file:", out)
        self.assertIn("backend:", out)


if __name__ == "__main__":
    unittest.main()
