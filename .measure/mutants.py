"""One deliberate break per new decision of the covers cut, run by the repo's own mutate.py."""
import subprocess
import sys

CT = 'q-system/.q-system/scripts/covers-trace.py'
SEL = 'q-system/.q-system/tests/test_every_test_is_selectable.py'
T_CT = 'q-system/.q-system/tests/test_covers_trace.py'
DECL = 'q-system/.q-system/capability/expected_tests/'
ROWS = [
    ('a red or cut off trace proves nothing', CT, 'if row is None or row["rc"] or row["to"]:', 'if row is None:', T_CT),
    ('a git read keeps the test on every change', CT, '    if reads_git(row) and not git_reason:\n        return None', '    if False:\n        return None', T_CT),
    ('a git_reason is what lets it go', CT, '    if reads_git(row) and not git_reason:\n        return None', '    if reads_git(row):\n        return None', T_CT),
    ('a folder counts only when read nearly whole', CT, 'n >= FOLDER_SHARE * kinds[k]}', 'n >= 0 * kinds[k]}', T_CT),
    ('too many globs keep the test on every change', CT, 'if len(globs) > MAX_GLOBS:', 'if False:', T_CT),
    ('a git read with covers and no reason is red', CT, 'if reads_git(row) and not reasons.get(test):', 'if False:', T_CT),
    ('unproven or too many left is red', CT, 'return 1 if bad or unproven or left > MAX_LEFT else 0', 'return 1 if bad else 0', T_CT),
    ('the trace ends with the test', CT, '[ ! -s "$rc" ]; do sleep 0.2', 'true; do sleep 0.2', T_CT),
    ('a failed open is not a read', CT, 'if not name or "= -1" in line:', 'if not name:', T_CT),
    ('a scanner that says nothing is red', SEL, 'silent if not why and not e.get("covers") else []', '[]', None),
]
bad = 0
for name, f, a, r, test in ROWS:
    if test is None:
        continue
    got = subprocess.run([sys.executable, 'plugins/prd-os/scripts/mutate.py', '--file', f, '--anchor', a,
                          '--replacement', r, '--', sys.executable, '-m', 'pytest', '-q', '-x', test],
                         capture_output=True, text=True)
    verdict = next((x for x in got.stdout.splitlines() if 'verdict' in x.lower()), got.stdout[-200:] + got.stderr[-300:])
    print(f'{got.returncode}  {name}: {verdict.strip()}', flush=True)
    bad += got.returncode != 0
# The last rule reads the real declarations: take the reason away from one and it must go red.
import glob, json
p = next(p for p in sorted(glob.glob(DECL + '*.json')) if json.load(open(p)).get('always'))
keep = open(p).read()
cmd = [sys.executable, '-m', 'pytest', '-q', SEL, '-k', 'scans_the_tree']
green = subprocess.run(cmd, capture_output=True, text=True).returncode
d = json.loads(keep)
d.pop('always')
open(p, 'w').write(json.dumps(d, indent=2) + '\n')
red = subprocess.run(cmd, capture_output=True, text=True)
open(p, 'w').write(keep)
ok = green == 0 and red.returncode == 1 and d['path'] in red.stdout
print(f"{0 if ok else 1}  a scanner that says nothing is red: {'KILLED' if ok else 'SURVIVED'} (green before: {green == 0}) {d['path']}")
sys.exit(1 if bad or not ok else 0)
