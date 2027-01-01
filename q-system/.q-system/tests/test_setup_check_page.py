"""The setup check page is there, complete and linked, and its commands parse (ASK-8317)."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PAGE = ROOT / "q-system/methodology/claude-code-setup-check.md"


def test_every_item_says_when_it_passes():
    items = re.split(r"^### (\d+)\. ", PAGE.read_text(encoding="utf-8"), flags=re.M)[1:]
    assert sorted(map(int, items[::2])) == list(range(1, 13))
    assert [n for n, body in zip(items[::2], items[1::2]) if "**PASS when:**" not in body] == []


def test_its_commands_parse():
    blocks = re.findall(r"^```bash\n(.*?)^```", PAGE.read_text(encoding="utf-8"), flags=re.M | re.S)
    bad = [b for b in blocks if subprocess.run(["bash", "-n"], input=b, text=True, check=False).returncode]
    assert blocks and not bad, bad


def test_the_setup_guide_links_it():
    guide = ROOT / "SETUP.md"   # an instance has no SETUP.md; the page alone reaches it
    assert not guide.exists() or "q-system/methodology/claude-code-setup-check.md" in guide.read_text(encoding="utf-8")
