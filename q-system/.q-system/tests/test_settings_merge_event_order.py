"""ASK-5856: the merged settings.json must not depend on PYTHONHASHSEED.

Scar: kipi-settings-merge.py built its event list with set(), so every real
sync could rewrite .claude/settings.json with a reordered hooks block (four
dry runs of one instance gave four config-commit sizes). The test runs the
real CLI twice, with two hash seeds, on temp copies, and compares bytes.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.normpath(os.path.join(HERE, "..", "..", "..", "kipi-settings-merge.py"))

TEMPLATE_EVENTS = ["SessionStart", "PreToolUse", "PostToolUse", "Stop", "PreCompact",
                   "UserPromptSubmit", "SubagentStop", "Notification"]
INSTANCE_ONLY = ["InstanceZeta", "InstanceAlpha", "InstanceMid", "InstanceBeta"]


def _hook(name):
    return {"hooks": [{"type": "command", "command": "bash ./own/%s.sh" % name}]}


def _run(seed, tmp):
    template = {"hooks": {e: [_hook("t-" + e)] for e in TEMPLATE_EVENTS}}
    existing = {"hooks": {e: [_hook("i-" + e)] for e in INSTANCE_ONLY}}
    tpath = os.path.join(tmp, "template.json")
    ipath = os.path.join(tmp, "seed%s" % seed, "settings.json")
    os.makedirs(os.path.dirname(ipath))
    with open(tpath, "w") as f:
        json.dump(template, f)
    with open(ipath, "w") as f:
        json.dump(existing, f)
    env = dict(os.environ, PYTHONHASHSEED=str(seed), PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, SCRIPT, tpath, ipath], env=env,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    with open(ipath, "rb") as f:
        return f.read()


class EventOrder(unittest.TestCase):
    def test_bytes_identical_across_hash_seeds(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = _run(1, tmp), _run(2, tmp)
        self.assertEqual(a, b)

    def test_template_order_then_instance_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = json.loads(_run(1, tmp))
        self.assertEqual(list(out["hooks"]), TEMPLATE_EVENTS + INSTANCE_ONLY)


if __name__ == "__main__":
    unittest.main()
