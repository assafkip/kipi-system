"""One deliberate break per new decision, for the branch named on the command line. Uses the repo's own mutate.py."""
import subprocess
import sys

S = 'q-system/.q-system/scripts/'
G, TG = S + 'merge-bypass-gate.py', S + 'test_merge_bypass_gate_shared_checkout.py'
P, TP = S + 'gate_parts.py', S + 'test_gate_parts.py'
ROWS = {
    'ask-7719-switch-guard': [
        ('the check is asked at all', G, '_push_verdict(seg, cur_dir) or _switch_verdict(seg, cur_dir)', '_push_verdict(seg, cur_dir)', TG),
        ('only the shared checkouts', G, 'str(Path(top).resolve()) not in _shared_checkouts()', 'False', TG),
        ('-C names the folder', G, 'where = _resolve_dir(seg[i + 1], where) if seg[i + 1] else where', 'where = where', TG),
        ('an unknown -C folder is not judged', G, '            if where is None:\n                return None\n        i += 2', '            where = where or cwd\n        i += 2', TG),
        ('a flag that makes or leaves a branch', G, '    if not moves:\n', '    if True:\n', TG),
        ('back to main stays allowed', G, 'if not names or names[0] in PROTECTED_BRANCHES:', 'if not names:', TG),
        ('files are not a branch', G, '            return None         # files, not a branch', '            pass', TG),
        ('a branch is not files', G, 'if verb == "checkout" and (len(names) > 1', 'if verb == "checkout" and (True or len(names) > 1', TG),
        ('its own remedy', G, 'reason if reason.startswith(SWITCH_SAYS) else f"{reason}\\n{REMEDY}"', 'f"{reason}\\n{REMEDY}"', TG),
    ],
    'ask-7719-machines': [
        ('a test named for the browser', P, 'if BROWSER_NAME.match(Path(test).name):', 'if False:', TP),
        ('a test whose text opens one', P, 'return bool(BROWSER_WORDS.search((root / test).read_text(errors="replace")))', 'return False', TP),
        ('the plan says so', P, '"browser": any(needs_browser(root, t) for t in p)', '"browser": False', TP),
        ('the job listens', '.github/workflows/validate.yml', 'if: matrix.part.browser\n', "if: matrix.part.os == 'ubuntu-latest'\n", TP),
    ],
}
bad = 0
for name, f, a, r, test in ROWS[sys.argv[1]]:
    got = subprocess.run([sys.executable, 'plugins/prd-os/scripts/mutate.py', '--file', f, '--anchor', a,
                          '--replacement', r, '--', sys.executable, '-m', 'pytest', '-q', '-x', test],
                         capture_output=True, text=True)
    verdict = next((x for x in got.stdout.splitlines() if 'verdict' in x.lower()), got.stdout[-200:] + got.stderr[-300:])
    print(f'{got.returncode}  {name}: {verdict.strip()}', flush=True)
    bad += got.returncode != 0
sys.exit(1 if bad else 0)
