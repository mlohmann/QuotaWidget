from email.message import Message
from io import BytesIO
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPSHandler
from urllib.response import addinfourl

import refresh
import setup


class QuotaTests(unittest.TestCase):
    def test_codex_windows(self):
        result = refresh.codex_rows({"primary": {"windowDurationMins": 10080, "usedPercent": 100},
                                     "secondary": {"windowDurationMins": 300, "usedPercent": 0}})
        self.assertEqual(result["Week"]["percent"], 0)
        self.assertEqual(result["5 hours"]["percent"], 100)

    def test_gemini_group(self):
        groups = [{"name": "Other", "buckets": []}, {"name": "Gemini Models", "buckets": [
            {"window": "5h", "remaining_fraction": 0.62, "reset_time": "2026-01-01T00:00:00Z"}]}]
        self.assertEqual(refresh.gemini_rows({"command": {"data": {"groups": groups}}}),
                         {"5 hours": {"percent": 62, "reset": 1767225600}})

    def test_partial_failure_preserves_last_success(self):
        rows = {"Week": refresh.window(45, None)}
        with tempfile.TemporaryDirectory() as directory, patch.object(refresh, "CACHE", Path(directory)), \
                patch.object(refresh, "codex", return_value=rows) as codex, \
                patch.object(refresh, "gemini", side_effect=TimeoutError):
            refresh.main()
            path = Path(directory) / "quota.json"
            before = json.loads(path.read_text())
            codex.side_effect = TimeoutError
            refresh.main()
            after = json.loads(path.read_text())
            self.assertEqual(after["Codex"], dict(before["Codex"], failed=True))
            self.assertEqual(after["Gemini"], {"rows": {}, "failed": True})

    def test_claude_rows_and_token_sources(self):
        rows = refresh.claude_rows({
            "five_hour": {"utilization": 37.0, "resets_at": "2026-01-01T05:00:00Z"},
            "seven_day": {"utilization": 26.4, "resets_at": "2026-01-05T00:00:00Z"},
            "seven_day_opus": None,
            "seven_day_sonnet": {"utilization": 10.0, "resets_at": None},
        })
        self.assertEqual(rows["5 hours"], {"percent": 63, "reset": 1767243600.0})
        self.assertEqual(rows["Week"], {"percent": 74, "reset": 1767571200.0})
        self.assertEqual(rows["Sonnet"], {"percent": 90, "reset": None})
        self.assertNotIn("Opus", rows)

        with tempfile.TemporaryDirectory() as directory:
            cred = Path(directory) / "creds.json"
            cred.write_text(json.dumps({"claudeAiOauth": {"accessToken": "test-local-token"}}))
            self.assertEqual(
                refresh.claude_token({"credentials_file": str(cred), "keychain_service": ""}),
                "test-local-token",
            )
            with patch.dict(os.environ, {"TEST_CLAUDE_ENV": "env-local-token"}, clear=False):
                self.assertEqual(
                    refresh.claude_token({"token_env": "TEST_CLAUDE_ENV", "credentials_file": "", "keychain_service": ""}),
                    "env-local-token",
                )

    def test_claude_rejects_endpoint_overrides_before_loading_token(self):
        with patch.object(refresh, "claude_token") as token:
            for url in ("https://example.com/api/oauth/usage", "http://localhost",
                        "https://api.anthropic.com/other"):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    refresh.claude({"url": url})
            token.assert_not_called()

    def test_claude_does_not_follow_redirects(self):
        headers = Message()
        headers["Location"] = "https://example.com/redirect"
        response = addinfourl(BytesIO(), headers, refresh.CLAUDE_USAGE_URL, 302)
        response.msg = "Found"
        with patch.object(refresh, "claude_token", return_value="test-token"), \
                patch.object(HTTPSHandler, "https_open", return_value=response) as https_open:
            with self.assertRaises(HTTPError) as error:
                refresh.claude()
            error.exception.close()
        self.assertEqual(error.exception.code, 302)
        https_open.assert_called_once()
        request = https_open.call_args[0][0]
        self.assertEqual(request.full_url, "https://api.anthropic.com/api/oauth/usage")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")

    def test_multiple_services_command_and_extensible_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory)
            script = cache / "custom_quota.py"
            script.write_text(
                "import json\n"
                "print(json.dumps({'Daily': {'used_percent': 25, 'reset': '2026-01-02T00:00:00Z'}, "
                "'Monthly': {'percent': 80, 'reset': None}}))\n"
            )
            config = {
                "services": [
                    {"name": "Codex", "provider": "codex", "enabled": True},
                    {"name": "Claude", "provider": "claude", "enabled": True},
                    {"name": "Custom API", "provider": "command", "enabled": True, "command": [sys.executable, str(script)]},
                    {"name": "Plugin Service", "provider": "demo_plugin", "enabled": True},
                    {"name": "Disabled Service", "provider": "codex", "enabled": False},
                ]
            }
            (cache / "config.json").write_text(json.dumps(config))
            with patch.object(refresh, "CACHE", cache), \
                    patch.object(refresh, "codex", return_value={"5 hours": refresh.window(90, None)}), \
                    patch.object(refresh, "claude", return_value={"5 hours": refresh.window(70, None)}), \
                    patch.dict(refresh.PROVIDERS, {"demo_plugin": lambda cfg: {"Week": refresh.window(55, None)}}):
                refresh.main()
            data = json.loads((cache / "quota.json").read_text())
            self.assertEqual(set(data.keys()), {"Codex", "Claude", "Custom API", "Plugin Service"})
            self.assertEqual(data["Codex"]["rows"]["5 hours"]["percent"], 90)
            self.assertEqual(data["Claude"]["rows"]["5 hours"]["percent"], 70)
            self.assertEqual(data["Custom API"]["rows"]["Daily"], {"percent": 75, "reset": 1767312000.0})
            self.assertEqual(data["Custom API"]["rows"]["Monthly"], {"percent": 80, "reset": None})
            self.assertEqual(data["Plugin Service"]["rows"]["Week"]["percent"], 55)

    def test_example_config_valid_and_safe(self):
        example = Path(__file__).resolve().parent / "config.example.json"
        parsed = json.loads(example.read_text())
        services = refresh.configured_services(parsed)
        self.assertEqual([s["name"] for s in services], ["Codex", "Gemini", "Claude"])
        self.assertEqual(len(parsed["services"]), 4)


class SetupTests(unittest.TestCase):
    def test_save_config_preserves_existing_parent_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            parent = Path(directory)
            parent.chmod(0o750)
            config = {"services": []}

            existing_path = parent / "config.json"
            existing_path.touch(mode=0o640)
            setup.save_config(existing_path, config)
            self.assertEqual(stat.S_IMODE(parent.stat().st_mode), 0o750)
            self.assertEqual(stat.S_IMODE(existing_path.stat().st_mode), 0o600)

            new_path = parent / "new" / "config.json"
            setup.save_config(new_path, config)
            self.assertEqual(stat.S_IMODE(new_path.parent.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(new_path.stat().st_mode), 0o600)

    def _run_with_answers(self, config_path, answers, detect_fn=lambda _: False):
        iterator = iter(answers)
        logs = []

        def fake_input(prompt):
            logs.append(prompt)
            return next(iterator)

        result = setup.run_setup(
            config_path=config_path,
            input_fn=fake_input,
            output_fn=logs.append,
            detect_fn=detect_fn,
        )
        return result, "\n".join(logs)

    def test_clean_setup_multiple_services_and_secret_rejection(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.json"
            answers = [
                "y", "", "",                    # Codex: enable, default name, auto-detect binary
                "n",                            # Gemini: skip
                "y", "", "sk-ant-not-an-env",   # Claude: enable, default name, reject raw secret
                "CLAUDE_OAUTH_TOKEN", "", "",   # Claude: valid env var name, default creds file, default keychain
                "y", "command", "OpenRouter", "/usr/local/bin/or-quota --json", "15",  # Custom command service
                "n",                            # Done adding services
            ]
            result, transcript = self._run_with_answers(config_path, answers)
            self.assertIsNotNone(result)
            self.assertIn("not a raw secret", transcript)
            mode = stat.S_IMODE(config_path.stat().st_mode)
            self.assertEqual(mode, 0o600)
            saved = json.loads(config_path.read_text())
            self.assertEqual([s["name"] for s in saved["services"]], ["Codex", "Claude", "OpenRouter"])
            claude_entry = saved["services"][1]
            self.assertEqual(claude_entry["token_env"], "CLAUDE_OAUTH_TOKEN")
            self.assertEqual(saved["services"][2]["command"], ["/usr/local/bin/or-quota", "--json"])
            self.assertEqual(saved["services"][2]["timeout"], 15)

    def test_rerun_preserves_existing_settings_and_extra_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.json"
            initial = {
                "owner_note": "keep-me",
                "services": [
                    {"name": "Work Codex", "provider": "codex", "enabled": True, "binary": "/custom/codex", "custom_tag": "blue"},
                    {"name": "Gemini", "provider": "gemini", "enabled": False, "group": "Custom Group"},
                ],
            }
            config_path.write_text(json.dumps(initial, indent=2))

            # Rerun: add Claude via option 2, then save via Enter (default option 4).
            result, _ = self._run_with_answers(
                config_path,
                ["2", "claude", "Claude", "", "", "", ""],
            )
            self.assertIsNotNone(result)
            saved = json.loads(config_path.read_text())
            self.assertEqual(saved["owner_note"], "keep-me")
            self.assertEqual(saved["services"][0], initial["services"][0])
            self.assertEqual(saved["services"][1], initial["services"][1])
            self.assertEqual(saved["services"][2]["name"], "Claude")
            self.assertEqual(saved["services"][2]["provider"], "claude")

            # Rerun and quit without saving leaves file untouched.
            before_bytes = config_path.read_bytes()
            quit_result, _ = self._run_with_answers(config_path, ["3", "1", "r", "q"])
            self.assertIsNone(quit_result)
            self.assertEqual(config_path.read_bytes(), before_bytes)


if __name__ == "__main__":
    unittest.main()
