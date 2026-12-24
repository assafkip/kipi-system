"""Which git commands the tests that always run because of git really run in THIS checkout."""
import collections
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

root, out = Path(sys.argv[1]).resolve(), sys.argv[2]
sys.path.insert(0, str(root / 'q-system/.q-system/scripts'))
s = importlib.util.spec_from_file_location('capability_gate', root / 'q-system/.q-system/scripts/capability-gate.py')
gate = importlib.util.module_from_spec(s)
s.loader.exec_module(gate)
real = shutil.which('git')
d = Path(tempfile.mkdtemp())
log = d / 'log'
# Its own absolute git dir says which repository a command reads, whatever the folder or -C.
(d / 'git').write_text(f'''#!/usr/bin/env python3
import os, subprocess, sys
real, args = {real!r}, sys.argv[1:]
pre, i = [], 0
while i < len(args) and args[i].startswith('-'):
    n = 2 if args[i] in ('-C', '-c', '--git-dir', '--work-tree') else 1
    pre += args[i:i + n]
    i += n
top = subprocess.run([real, *pre, 'rev-parse', '--absolute-git-dir'], capture_output=True, text=True).stdout.strip()
if top.startswith({str(root)!r} + '/.git'):
    with open({str(log)!r}, 'a') as f:
        f.write(' '.join(args[i:])[:160].replace(chr(10), ' ') + chr(10))
os.execv(real, [real, *args])
''')
(d / 'git').chmod(0o755)
errors, notes, rows = [], [], {}
m = gate.load_manifest(root, errors)
plain = gate.run_contained


def run(cmd, cwd, env, timeout):
    log.write_text('')
    got = plain(cmd, cwd, {**env, 'PATH': f"{d}:{env.get('PATH', '')}"}, timeout * 3)
    test = os.path.relpath(next(c for c in cmd if c.startswith(str(root))), root)
    n = collections.Counter(log.read_text().splitlines())
    rows[test] = {'rc': got.returncode, 'git': n.most_common(40)}
    print(f'== {test} rc={got.returncode}')
    for c, k in n.most_common(12):
        print(f'   {k:4} git {c}', flush=True)
    return got


gate.run_contained = run
for e in m['expected_tests']:
    if 'through git' in (e.get('always') or '') and e.get('os') != 'mac':
        gate.run_tests(root, {**m, 'expected_tests': [{**e, 'serial': True, 'serial_reason': 'measured'}]}, 'skeleton', errors, notes)
json.dump(rows, open(out, 'w'))
