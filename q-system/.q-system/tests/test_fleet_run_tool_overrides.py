"""ASK-7844: model-specific tool-schema overrides in fleet-run.sh's build config.

No live model: opencode is a stub that captures OPENCODE_CONFIG_CONTENT.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

QS = Path(__file__).resolve().parents[1]
SCRIPT = QS / "scripts" / "fleet-run.sh"
ERGO = "bedrock:us.amazon.ergo-1.0"
KIMI = "bedrock:us.moonshotai.kimi-k3.1"
OTHER = "bedrock:us.amazon.nova-pro-v1:0"


class ToolOverrides(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.opencode = self.tmp / "opencode-stub"
        self.opencode.write_text(
            "#!/usr/bin/env bash\n"
            f'printf "%s" "${{OPENCODE_CONFIG_CONTENT:-}}" > "{self.tmp}/config"\n'
            "echo built\n"
        )
        self.opencode.chmod(0o755)

    def config_for(self, model, prior=None):
        env = dict(
            os.environ,
            HOME=str(self.tmp),
            KIPI_STATE_DIR=str(self.tmp / "state"),
            KIPI_OPENCODE_BIN=str(self.opencode),
            KIPI_BEDROCK_PROBE="true",
        )
        env.pop("KIPI_ROUTE_SEAT", None)
        if prior is None:
            env.pop("OPENCODE_CONFIG_CONTENT", None)
        else:
            env["OPENCODE_CONFIG_CONTENT"] = prior
        r = subprocess.run(
            ["bash", str(SCRIPT), "build", "--model", model,
             "--dir", str(self.tmp), "--", "work the ticket"],
            capture_output=True, text=True, env=env, timeout=30,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return (self.tmp / "config").read_text()

    def test_ergo_gets_linear_and_miyo_overrides(self):
        config = json.loads(self.config_for(ERGO, '{"tools":{"keep_me":false}}'))
        self.assertEqual(
            config["tools"],
            {"keep_me": False, "linear_*": False, "miyo_*": False},
            config,
        )
        self.assertTrue(Path(config["shell"]).is_file(), config)
        config = json.loads(self.config_for(ERGO))
        self.assertEqual(
            config["tools"],
            {"linear_*": False, "miyo_*": False},
            config,
        )

    def test_kimi_keeps_miyo_workaround_without_linear_schema(self):
        config = json.loads(self.config_for(KIMI, '{"tools":{"keep_me":false}}'))
        self.assertEqual(
            config["tools"],
            {"keep_me": False, "miyo_*": False},
            config,
        )
        self.assertTrue(Path(config["shell"]).is_file(), config)
        config = json.loads(self.config_for(KIMI))
        self.assertEqual(config["tools"], {"miyo_*": False}, config)

    def test_other_models_are_byte_identical(self):
        raw = '{"tools":{"keep_me":false}}'
        config = json.loads(self.config_for(OTHER, raw))
        self.assertTrue(Path(config.pop("shell")).is_file(), config)
        self.assertEqual(config, json.loads(raw))
        config = json.loads(self.config_for(OTHER))
        self.assertNotIn("tools", config, config)


if __name__ == "__main__":
    unittest.main()
