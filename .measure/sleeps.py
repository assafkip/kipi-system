"""How long each test file sleeps in shell: a `sleep` first on PATH that writes down what it was asked."""
import collections
import importlib.util
import json
import os
import sys
import tempfile
import time
from pathlib import Path

root, shard, of, out = Path(sys.argv[1]).resolve(), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
sys.path.insert(0, str(root / 'q-system/.q-system/scripts'))
s = importlib.util.spec_from_file_location('capability_gate', root / 'q-system/.q-system/scripts/capability-gate.py')
gate = importlib.util.module_from_spec(s)
s.loader.exec_module(gate)
d = Path(tempfile.mkdtemp())
log = d / 'log'
(d / 'bin').mkdir()
(d / 'bin/sleep').write_text(f'''#!/bin/sh
a=$(date +%s.%N)
/usr/bin/sleep "$@"
r=$?
echo "$* $(echo "$(date +%s.%N) - $a" | bc) $(ps -o args= -p $PPID | tr '\\n' ' ' | cut -c1-120)" >> {log}
exit $r
''')
(d / 'bin/sleep').chmod(0o755)
os.environ['PATH'] = f"{d}/bin:{os.environ['PATH']}"
errors, notes, rows = [], [], {}
m = gate.load_manifest(root, errors)
plain = gate.run_contained


def run(cmd, cwd, env, timeout):
    log.write_text('')
    env = {**env, 'PATH': f"{d}/bin:{env.get('PATH', '')}"}
    t = time.monotonic()
    got = plain(cmd, cwd, env, timeout)
    test = os.path.relpath(next(c for c in cmd if c.startswith(str(root))), root)
    n = collections.Counter()
    for line in log.read_text().splitlines():
        p = line.split(' ', 2)
        if len(p) == 3:
            n[p[0], p[2].split('/')[-1][:60]] += float(p[1] or 0)
    rows[test] = {'wall': round(time.monotonic() - t, 1), 'rc': got.returncode,
                  'sleeps': [[a, b, round(v, 1)] for (a, b), v in n.most_common(6)]}
    return got


gate.run_contained = run
todo = sorted((e for e in m['expected_tests'] if e.get('os') != 'mac'), key=lambda e: e['path'])
for e in todo[shard::of]:
    gate.run_tests(root, {**m, 'expected_tests': [{**e, 'serial': True, 'serial_reason': 'measured'}]}, 'skeleton', errors, notes)
json.dump(rows, open(out, 'w'))
for t, r in sorted(rows.items(), key=lambda kv: -sum(x[2] for x in kv[1]['sleeps']))[:12]:
    print(r['wall'], r['rc'], t, r['sleeps'][:3])
