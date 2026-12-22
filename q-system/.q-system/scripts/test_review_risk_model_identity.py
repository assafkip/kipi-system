#!/usr/bin/env python3
"""One model under two names is one signal (ASK-7787, review-tier.py --risk).

Scar: kipi-system PR 1337 (HIGH launchd) merged 2026-12-21 08:52Z on a primary
record reviewed_by "codex:primary/gpt-5.6-sol" and a second-seat record reviewed_by
"gpt-5.6-sol" at the same head. second_signal compared the two strings, saw them
differ and called it a second signal. The fixtures are those two real records
(home path shortened) and that PR's real path list.

Runs the REAL script by subprocess; every input lives in the fixture dir or a
tempdir, nothing reads a live data path.
"""
import json
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
TIER = HERE / "review-tier.py"
FX = HERE / "test" / "fixtures" / "ask7787-model-identity"
SHA = "60ab6c3604ec137e86c73e056fef983b49d1baab"
FAILS = []


def check(name, cond, detail=""):
    print(("  ok: " if cond else "FAIL: ") + name + ("" if cond else f" ({detail})"))
    if not cond:
        FAILS.append(name)


def run(prim, sec, paths=FX / "pr-1337.paths", sha=SHA):
    p = subprocess.run([sys.executable, str(TIER), "--risk", "--paths-file", str(paths),
                        "--sha", sha, "--primary-record", str(prim), "--second-record", str(sec)],
                       capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr).strip()


def with_by(tmp, src, name, by):
    d = json.loads(src.read_text())
    if by is None:
        d.pop("reviewed_by", None)
    else:
        d["reviewed_by"] = by
    out = tmp / name
    out.write_text(json.dumps(d))
    return out


def main():
    prim, sec = FX / "pr-1337.primary.json", FX / "pr-1337.second.json"
    rc, out = run(prim, sec)
    check("real PR 1337 pair (codex:primary/gpt-5.6-sol + gpt-5.6-sol) is one model: held",
          rc == 11, f"rc={rc} out={out}")
    with tempfile.TemporaryDirectory() as t:
        tmp = pathlib.Path(t)
        same = [
            ("trailing space", "codex:primary/gpt-5.6-sol", "gpt-5.6-sol "),
            ("case", "claude-opus-5", "Claude-Opus-5"),
            ("other codex login, same model", "codex:primary/gpt-5.6-sol", "codex:secondary/gpt-5.6-sol"),
            ("bedrock id vs bare model", "bedrock:us.moonshotai.kimi-k3.1", "kimi-k3.1"),
            ("bedrock vendor id vs claude name", "bedrock:us.anthropic.claude-opus-5-v1:0", "claude-opus-5"),
            ("cli alias vs full name", "opus", "claude-opus-5"),
            ("primary with no reviewed_by", None, "gpt-5.6-sol"),
        ]
        for i, (label, p_by, s_by) in enumerate(same):
            rc, out = run(with_by(tmp, prim, f"p{i}.json", p_by), with_by(tmp, sec, f"s{i}.json", s_by))
            check(f"same model, {label}: held", rc == 11, f"rc={rc} out={out}")
        other = [
            ("codex primary, claude seat", "codex:primary/gpt-5.6-sol", "claude-opus-5"),
            ("kimi primary, claude seat", "bedrock:us.moonshotai.kimi-k3.1", "claude-opus-5"),
            ("claude primary, gpt seat", "claude-opus-5", "gpt-5.6-sol"),
            ("two gpt models", "codex:primary/gpt-5.6-sol", "gpt-6-astra"),
        ]
        for i, (label, p_by, s_by) in enumerate(other):
            rc, out = run(with_by(tmp, prim, f"op{i}.json", p_by), with_by(tmp, sec, f"os{i}.json", s_by))
            check(f"different models, {label}: allowed (control)", rc == 0, f"rc={rc} out={out}")
    if FAILS:
        print(f"FAIL: {len(FAILS)} case(s): {FAILS}")
        return 1
    print("PASS: review-tier --risk model identity")
    return 0


if __name__ == "__main__":
    sys.exit(main())
