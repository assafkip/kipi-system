"""ASK-7844: model-specific tool-schema overrides in fleet-run.sh's build config.

No live model: opencode is a stub that captures OPENCODE_CONFIG_CONTENT.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

QS = Path(__file__).resolve().parents[1]
SCRIPT = QS / "scripts" / "fleet-run.sh"
ERGO = "bedrock:us.amazon.ergo-1.0"
OTHER = "bedrock:us.amazon.nova-pro-v1:0"


class ToolOverrides(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.opencode = self.tmp / "opencode-stub"
        self.opencode.write_text(
            "#!/usr/bin/env bash\n"
            f'printf "%s" "${{OPENCODE_CONFIG_CONTENT:-}}" > "{self.tmp}/config"\n'
            # Write-protected folders, as a chief test leaves them, and a hard link to a file outside.
            'd="$TMPDIR/opencode/copy/ro/in"; mkdir -p "$d"\n'
            f'[ -e "{self.tmp}/outside" ] || {{ touch "{self.tmp}/outside"; chmod 444 "{self.tmp}/outside"; }}\n'
            f'ln "{self.tmp}/outside" "$d/f"; chmod 555 "$d" "$TMPDIR/opencode/copy/ro"\n'
            f'printf "%s" "$TMPDIR" > "{self.tmp}/tmpdir"\n'
            f'[ ! -e "{self.tmp}/hang" ] || sleep 60\n'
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
            TMPDIR=str(self.tmp),  # a build sweeps $TMPDIR/opencode: never the real one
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

    def test_a_build_does_not_wait_for_an_open_stdin(self):
        stub = self.tmp / "opencode-reads"
        stub.write_text("#!/usr/bin/env bash\ncat > /dev/null\necho built\n")   # as opencode run does
        stub.chmod(0o755)
        env = dict(os.environ, HOME=str(self.tmp), KIPI_STATE_DIR=str(self.tmp / "state"),
                   KIPI_OPENCODE_BIN=str(stub), KIPI_BEDROCK_PROBE="true", TMPDIR=str(self.tmp))
        env.pop("KIPI_ROUTE_SEAT", None)
        r, w = os.pipe()   # the write end stays open: a caller that never says "end"
        p = subprocess.Popen(["bash", str(SCRIPT), "build", "--model", ERGO, "--dir", str(self.tmp), "--", "x"],
                             env=env, start_new_session=True, stdin=r, stdout=subprocess.PIPE, text=True)
        try:
            out, _ = p.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            self.fail("the build waits for input")
        finally:
            os.close(r)
            os.close(w)
        self.assertEqual(p.returncode, 0)
        self.assertIn("built", out)

    def killed_build(self, sig):
        """The worker's kill: a signal to the whole group. Returns the build's temp folder."""
        (self.tmp / "hang").touch()
        (self.tmp / "tmpdir").unlink(missing_ok=True)
        env = dict(os.environ, HOME=str(self.tmp), KIPI_STATE_DIR=str(self.tmp / "state"),
                   KIPI_OPENCODE_BIN=str(self.opencode), KIPI_BEDROCK_PROBE="true", TMPDIR=str(self.tmp))
        env.pop("KIPI_ROUTE_SEAT", None)
        p = subprocess.Popen(["bash", str(SCRIPT), "build", "--model", ERGO, "--dir", str(self.tmp), "--", "x"],
                             env=env, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(300):
            if (self.tmp / "tmpdir").is_file() and (self.tmp / "tmpdir").read_text():
                break
            time.sleep(0.1)
        os.killpg(p.pid, sig)
        p.wait(timeout=30)
        (self.tmp / "hang").unlink()
        return Path((self.tmp / "tmpdir").read_text())

    def test_a_builds_temp_folder_ends_with_the_build(self):
        self.config_for(ERGO)
        done = Path((self.tmp / "tmpdir").read_text())
        self.assertEqual(done.parent, self.tmp / "opencode", "outside the janitor's opencode-tmp rule")
        self.assertFalse(done.exists(), "it outlived a build that ended by itself")
        self.assertFalse(self.killed_build(signal.SIGTERM).exists(), "it outlived a TERM")
        killed = self.killed_build(signal.SIGKILL)
        self.assertTrue(killed.exists(), "KILL leaves it; without this the next line proves nothing")
        alive = self.tmp / "opencode" / f"build-{os.getpid()}.live"
        alive.mkdir()
        self.config_for(ERGO)
        self.assertFalse(killed.exists(), "the next build left a dead build's folder")
        self.assertTrue(alive.exists(), "the next build took a live build's folder")
        self.assertEqual((self.tmp / "outside").stat().st_mode & 0o777, 0o444,
                         "the cleanup changed the mode of a file outside the folder")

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

    def test_other_models_are_byte_identical(self):
        raw = '{"tools":{"keep_me":false}}'
        config = json.loads(self.config_for(OTHER, raw))
        self.assertTrue(Path(config.pop("shell")).is_file(), config)
        self.assertEqual(config, json.loads(raw))
        config = json.loads(self.config_for(OTHER))
        self.assertNotIn("tools", config, config)


if __name__ == "__main__":
    unittest.main()
